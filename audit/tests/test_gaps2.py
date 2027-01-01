from django.test import TestCase, override_settings
from django.urls import reverse

from audit import services
from audit.models import Risk
from controls import services as control_services
from core.models import Evidence, User
from core.scoping import scoped_queryset
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_project, make_user, join_project


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class DeletedAndHistoryTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.pm = make_user(self.kestrel, "marcus@kestrel.example", User.Role.PROJECT_MANAGER)
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.kestrel)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        join_project(self.auditor, make_project(self.kestrel))
        self.risk = Risk.objects.create(organization=self.kestrel, project=self.project,
                                        code="R-1", title="Fraud", likelihood="High", impact="High")
        self.blue_risk = Risk.objects.create(organization=self.blue, project=make_project(self.blue),
                                             code="R-9", title="Blue", likelihood="Low", impact="Low")

    def delete_risk(self, risk=None, admin=None):
        risk = risk or self.risk
        services.delete_record(admin or self.admin, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))

    # Deleted records

    def test_admin_sees_the_deleted_record(self):
        self.delete_risk()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("audit:deleted_list")), "R-1")

    def test_other_roles_cannot_open_the_deleted_list(self):
        self.delete_risk()
        for user in (self.pm, self.auditor, self.viewer, self.owner):
            self.client.force_login(user)
            with self.subTest(user=user.email):
                self.assertEqual(self.client.get(reverse("audit:deleted_list")).status_code, 403)

    def test_deleted_list_never_shows_another_organization(self):
        services.delete_record(self.blue_admin, model_key="risk", pk=self.blue_risk.pk,
                               expected_version=str(self.blue_risk.version))
        self.delete_risk()
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse("audit:deleted_list")), "R-9")

    def test_admin_restores_from_the_deleted_list(self):
        self.delete_risk()
        self.client.force_login(self.admin)
        r = self.client.post(reverse("audit:record_restore", args=["risk", self.risk.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(scoped_queryset(Risk, self.admin).filter(pk=self.risk.pk).exists())

    # Delete confirmation

    def test_confirmation_page_carries_the_version_for_a_manager(self):
        self.client.force_login(self.pm)
        r = self.client.get(reverse("audit:record_delete_confirm", args=["risk", self.risk.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, f'value="{self.risk.version}"')

    def test_confirmation_is_refused_to_viewers_and_business_users(self):
        url = reverse("audit:record_delete_confirm", args=["risk", self.risk.pk])
        for user in (self.viewer, self.owner):
            self.client.force_login(user)
            with self.subTest(user=user.email):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_confirmation_is_404_for_another_organization(self):
        self.client.force_login(self.pm)
        url = reverse("audit:record_delete_confirm", args=["risk", self.blue_risk.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    # History for controls and evidence

    def test_control_history_shows_the_old_and_new_title(self):
        old_title = self.control.title
        control_services.update_control(self.auditor, self.control.pk,
                                        expected_version=str(self.control.version), title="New title")
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:record_history", args=["control", self.control.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, old_title)
        self.assertContains(r, "New title")

    def test_control_history_is_refused_to_business_users_and_404_across_organizations(self):
        url = reverse("audit:record_history", args=["control", self.control.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.blue_admin)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_evidence_history_opens_for_the_audit_team(self):
        evidence = Evidence(organization=self.kestrel, control=self.control, uploaded_by=self.auditor,
                            original_filename="a.csv", sha256="c" * 64, size_bytes=1,
                            status=Evidence.Status.CLEAN)
        evidence.save()
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:record_history", args=["evidence", evidence.pk]))
        self.assertEqual(r.status_code, 200)
