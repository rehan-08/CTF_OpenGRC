from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse

from audit.models import ControlTest, Issue, Risk
from core.models import AuditEvent, ProjectMember, User
from core.tests.helpers import FAST_HASHERS, make_control, make_issue, make_org, make_project, make_user

LISTS = ["audit:risk_list", "audit:control_test_list", "audit:issue_list"]


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuditPageTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.kestrel)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.risk = Risk.objects.create(organization=self.kestrel, project=self.project,
                                        code="R-1", title="Vendor fraud",
                                        likelihood="High", impact="High")
        self.issue = make_issue(self.kestrel, title="Callback missing", project=self.project)
        self.test_row = ControlTest.objects.create(organization=self.kestrel, control=self.control,
                                                   round="Round 1", tester=self.auditor)
        self.blue_risk = Risk.objects.create(organization=self.blue,
                                             project=make_project(self.blue),
                                             code="R-9", title="Blue risk",
                                             likelihood="Low", impact="Low")
        self.blue_issue = make_issue(self.blue, title="Blue issue")

    def risk_data(self, **changes):
        data = {"project": self.project.pk, "objective": "", "code": "R-2",
                "title": "Duplicate payments", "description": "",
                "likelihood": "Medium", "impact": "High", "owner": "",
                "controls": [self.control.pk]}
        data.update(changes)
        return data

    def test_anonymous_users_are_sent_to_login(self):
        for name in LISTS:
            with self.subTest(url=name):
                r = self.client.get(reverse(name))
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse("accounts:login"), r["Location"])

    def test_business_user_is_forbidden_on_every_audit_page(self):
        self.client.force_login(self.owner)
        for name in LISTS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertEqual(self.client.get(reverse("audit:risk_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("audit:report")).status_code, 403)

    def test_viewer_reads_but_cannot_create(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("audit:risk_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("audit:risk_create")).status_code, 403)
        self.client.post(reverse("audit:risk_create"), self.risk_data())
        self.assertFalse(Risk.objects.filter(code="R-2").exists())

    def test_auditor_creates_a_risk_and_it_is_audited(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"), self.risk_data())
        self.assertEqual(r.status_code, 302)
        created = Risk.objects.get(code="R-2")
        self.assertEqual(created.organization, self.kestrel)
        self.assertEqual(list(created.controls.all()), [self.control])
        self.assertTrue(AuditEvent.objects.filter(action="audit.risk.created",
                                                  target_id=str(created.pk)).exists())

    def test_auditor_creates_a_control_test_with_the_signed_in_tester(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:control_test_create"), {
            "control": self.control.pk, "round": "Round 2", "performed_on": "",
            "result": "FAIL", "notes": "No callback recorded",
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ControlTest.objects.get(round="Round 2").tester, self.auditor)

    def test_auditor_creates_an_issue(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:issue_create"), {
            "project": self.project.pk, "control": self.control.pk, "title": "New issue",
            "description": "", "severity": "High", "status": "OPEN",
            "owner": "", "due_date": "",
        })
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Issue.objects.filter(title="New issue", organization=self.kestrel).exists())

    def test_invalid_rating_creates_nothing_and_shows_an_error(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"), self.risk_data(likelihood="Extreme"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Must be one of")
        self.assertFalse(Risk.objects.filter(code="R-2").exists())

    def test_unknown_testing_round_creates_nothing(self):
        self.client.force_login(self.auditor)
        self.client.post(reverse("audit:control_test_create"), {
            "control": self.control.pk, "round": "Round 9", "performed_on": "",
            "result": "PASS", "notes": "",
        })
        self.assertFalse(ControlTest.objects.filter(round="Round 9").exists())

    def test_duplicate_risk_code_in_a_project_is_refused_with_a_message(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"), self.risk_data(code="R-1"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "already exists")
        self.assertEqual(Risk.objects.filter(code="R-1").count(), 1)

    def test_detail_page_loads_for_read_roles_in_own_organization(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("audit:risk_detail", args=[self.risk.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("audit:control_test_detail", args=[self.test_row.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("audit:issue_detail", args=[self.issue.pk])).status_code, 200)

    def test_other_organization_records_are_not_found(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("audit:risk_detail", args=[self.blue_risk.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("audit:issue_detail", args=[self.blue_issue.pk])).status_code, 404)

    def test_invalid_record_id_is_not_found(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get("/audit/risks/not-a-uuid/").status_code, 404)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuditReportTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.project = make_project(self.org)
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.auditor, role="AUDITOR")

    def test_report_requires_sign_in(self):
        self.assertEqual(self.client.get(reverse("audit:report")).status_code, 302)

    def test_report_is_a_csv_attachment_and_is_audited(self):
        self.client.force_login(self.auditor)
        make_issue(self.org, project=self.project, title="Callback missing")
        r = self.client.get(reverse("audit:report"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertTrue(r["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertIn("Callback missing", r.content.decode())
        self.assertTrue(AuditEvent.objects.filter(action="audit.report.exported").exists())

    def test_formula_cells_are_neutralised(self):
        self.client.force_login(self.auditor)
        make_issue(self.org, project=self.project, title='=HYPERLINK("http://evil.example","x")')
        body = self.client.get(reverse("audit:report")).content.decode()
        self.assertIn("'=HYPERLINK", body)
        self.assertNotIn(',=HYPERLINK', body)

    def test_business_user_cannot_export(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("audit:report")).status_code, 403)
