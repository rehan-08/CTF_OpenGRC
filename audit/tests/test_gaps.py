from datetime import date

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse

from audit import services
from audit.models import Action, ControlTest, Issue, Objective, Result, Risk
from core.models import AuditEvent, Evidence, User
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import (FAST_HASHERS, make_action, make_control, make_issue, make_org,
                                make_project, make_user)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class GapBase(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.pm = make_user(self.kestrel, "marcus@kestrel.example", User.Role.PROJECT_MANAGER)
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.blue_user = make_user(self.blue, "bh@blue.example", User.Role.BUSINESS_USER)
        self.project = make_project(self.kestrel)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.test = ControlTest.objects.create(organization=self.kestrel, control=self.control,
                                               round="Round 1", tester=self.auditor)
        self.evidence = Evidence(organization=self.kestrel, control=self.control,
                                 uploaded_by=self.auditor, original_filename="a.csv",
                                 sha256="b" * 64, size_bytes=1, status=Evidence.Status.CLEAN)
        self.evidence.save()
        self.sample = services.create_sample(self.auditor, control_test=self.test,
                                             evidence=self.evidence, sample_ref="S-1")

    def risk(self, code="R-1"):
        return Risk.objects.create(organization=self.kestrel, project=self.project, code=code,
                                   title="Fraud", likelihood="High", impact="High")


class SampleAndActionUpdateTests(GapBase):
    def setUp(self):
        super().setUp()
        self.issue = make_issue(self.kestrel, project=self.project)
        self.action = make_action(organization=self.kestrel, owner=self.owner, title="Send form",
                                  due_date=date(2026, 12, 25), issue=self.issue)

    def test_auditor_updates_a_sample_result_and_it_is_audited(self):
        services.update_sample(self.auditor, self.sample.pk,
                               expected_version=str(self.sample.version), result=Result.PASS)
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.result, Result.PASS)
        event = AuditEvent.objects.get(action="audit.sample.updated")
        self.assertEqual(event.details["changes"]["result"]["new"], Result.PASS)

    def test_stale_sample_update_conflicts(self):
        with self.assertRaises(Conflict):
            services.update_sample(self.auditor, self.sample.pk, expected_version="99",
                                   result=Result.PASS)

    def test_invalid_sample_result_is_refused_and_nothing_changes(self):
        with self.assertRaises(InvalidInput):
            services.update_sample(self.auditor, self.sample.pk,
                                   expected_version=str(self.sample.version), result="MAYBE")
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.result, Result.NOT_TESTED)

    def test_business_user_cannot_update_a_sample(self):
        with self.assertRaises(PermissionDenied):
            services.update_sample(self.owner, self.sample.pk,
                                   expected_version=str(self.sample.version), result=Result.PASS)

    def test_another_organizations_sample_is_404(self):
        with self.assertRaises(Http404):
            services.update_sample(self.blue_admin, self.sample.pk,
                                   expected_version=str(self.sample.version), result=Result.PASS)

    def test_action_moves_open_to_done_and_back(self):
        services.update_action(self.pm, self.action.pk,
                               expected_version=str(self.action.version), status=Action.Status.DONE)
        self.action.refresh_from_db()
        self.assertEqual(self.action.status, Action.Status.DONE)
        services.update_action(self.pm, self.action.pk,
                               expected_version=str(self.action.version), status=Action.Status.OPEN)
        self.action.refresh_from_db()
        self.assertEqual(self.action.status, Action.Status.OPEN)

    def test_unknown_action_status_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_action(self.pm, self.action.pk,
                                   expected_version=str(self.action.version), status="CLOSED")

    def test_action_owner_from_another_organization_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_action(self.pm, self.action.pk,
                                   expected_version=str(self.action.version), owner=self.blue_user)

    def test_viewer_cannot_change_an_action(self):
        with self.assertRaises(PermissionDenied):
            services.update_action(self.viewer, self.action.pk,
                                   expected_version=str(self.action.version), title="x")


class ProjectTypeServiceTests(GapBase):
    def setUp(self):
        super().setUp()
        self.ptype = self.project.project_type

    def test_admin_changes_labels_with_a_version_check(self):
        services.update_project_type(self.admin, self.ptype.pk,
                                     expected_version=str(self.ptype.version),
                                     labels={"risk": "Hazard"})
        self.ptype.refresh_from_db()
        self.assertEqual(self.ptype.label("risk"), "Hazard")

    def test_unknown_record_type_in_labels_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_project_type(self.admin, self.ptype.pk,
                                         expected_version=str(self.ptype.version),
                                         labels={"ship": "x"})

    def test_bad_custom_field_key_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_project_type(self.admin, self.ptype.pk,
                                         expected_version=str(self.ptype.version),
                                         custom_fields=[{"key": "Bad Key", "label": "x",
                                                         "type": "text", "applies_to": ["risk"]}])

    def test_auditor_cannot_edit_a_project_type(self):
        with self.assertRaises(PermissionDenied):
            services.update_project_type(self.auditor, self.ptype.pk,
                                         expected_version=str(self.ptype.version), labels={})

    def test_stale_project_type_edit_conflicts(self):
        with self.assertRaises(Conflict):
            services.update_project_type(self.admin, self.ptype.pk, expected_version="99",
                                         labels={})

    def test_admin_creates_a_project_type_and_a_duplicate_code_conflicts(self):
        fields = dict(name="IT review", code="itgc", control_label="Control",
                      rating_scale=["Low", "High"], testing_rounds=["Round 1"],
                      labels={}, custom_fields=[])
        services.create_project_type(self.admin, **fields)
        with self.assertRaises(Conflict):
            services.create_project_type(self.admin, **fields)

    def test_unknown_field_on_create_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.create_project_type(self.admin, name="x", code="x", is_admin=True)


class DeleteAndRestoreTests(GapBase):
    def test_project_manager_deletes_a_risk_and_it_is_audited(self):
        risk = self.risk()
        services.delete_record(self.pm, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))
        self.assertFalse(scoped_queryset(Risk, self.pm).filter(pk=risk.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action="audit.risk.deleted",
                                                  target_id=str(risk.pk)).exists())

    def test_viewer_and_auditor_cannot_delete(self):
        risk = self.risk()
        for user in (self.viewer, self.auditor):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                services.delete_record(user, model_key="risk", pk=risk.pk,
                                       expected_version=str(risk.version))

    def test_stale_delete_conflicts(self):
        risk = self.risk()
        with self.assertRaises(Conflict):
            services.delete_record(self.pm, model_key="risk", pk=risk.pk, expected_version="99")

    def test_another_organizations_record_is_404_on_delete(self):
        risk = self.risk()
        with self.assertRaises(Http404):
            services.delete_record(self.blue_admin, model_key="risk", pk=risk.pk,
                                   expected_version=str(risk.version))

    def test_unknown_model_key_is_404(self):
        with self.assertRaises(Http404):
            services.delete_record(self.pm, model_key="user", pk=self.risk().pk,
                                   expected_version="1")

    def test_objective_with_live_risks_cannot_be_deleted(self):
        objective = Objective.objects.create(organization=self.kestrel, project=self.project,
                                             code="O-1", title="t")
        Risk.objects.create(organization=self.kestrel, project=self.project, objective=objective,
                            code="R-2", title="x", likelihood="High", impact="High")
        with self.assertRaises(Conflict):
            services.delete_record(self.pm, model_key="objective", pk=objective.pk,
                                   expected_version=str(objective.version))

    def test_control_test_with_samples_cannot_be_deleted(self):
        with self.assertRaises(Conflict):
            services.delete_record(self.pm, model_key="control_test", pk=self.test.pk,
                                   expected_version=str(self.test.version))

    def test_issue_with_actions_cannot_be_deleted(self):
        issue = make_issue(self.kestrel, project=self.project)
        make_action(organization=self.kestrel, owner=self.owner, title="t",
                    due_date=date(2026, 12, 25), issue=issue)
        with self.assertRaises(Conflict):
            services.delete_record(self.pm, model_key="issue", pk=issue.pk,
                                   expected_version=str(issue.version))

    def test_admin_restores_a_deleted_record(self):
        risk = self.risk()
        services.delete_record(self.admin, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))
        services.restore_record(self.admin, model_key="risk", pk=risk.pk)
        self.assertTrue(scoped_queryset(Risk, self.admin).filter(pk=risk.pk).exists())

    def test_project_manager_cannot_restore(self):
        risk = self.risk()
        services.delete_record(self.admin, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))
        with self.assertRaises(PermissionDenied):
            services.restore_record(self.pm, model_key="risk", pk=risk.pk)

    def test_restoring_a_live_record_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.restore_record(self.admin, model_key="risk", pk=self.risk().pk)

    def test_restore_is_refused_when_a_live_record_now_has_the_same_code(self):
        risk = self.risk("R-9")
        services.delete_record(self.admin, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))
        self.risk("R-9")
        with self.assertRaises(Conflict):
            services.restore_record(self.admin, model_key="risk", pk=risk.pk)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class GapPageTests(GapBase):
    def test_auditor_opens_the_risk_edit_page_with_a_version_field(self):
        risk = self.risk()
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:risk_edit", args=[risk.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="expected_version"')
        self.assertNotContains(r, 'name="project"')

    def test_edit_saves_and_a_stale_post_is_refused(self):
        risk = self.risk()
        self.client.force_login(self.auditor)
        url = reverse("audit:risk_edit", args=[risk.pk])
        data = {"expected_version": str(risk.version), "title": "Changed", "description": "",
                "likelihood": "High", "impact": "High", "owner": ""}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        risk.refresh_from_db()
        self.assertEqual(risk.title, "Changed")
        r = self.client.post(url, {**data, "title": "Stale"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "changed by someone else")

    def test_business_user_gets_403_on_the_edit_page(self):
        risk = self.risk()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("audit:risk_edit", args=[risk.pk])).status_code, 403)

    def test_other_organizations_risk_edit_is_404(self):
        blue_risk = Risk.objects.create(organization=self.blue,
                                        project=make_project(self.blue), code="R-9",
                                        title="b", likelihood="Low", impact="Low")
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("audit:risk_edit", args=[blue_risk.pk])).status_code, 404)

    def test_delete_needs_post(self):
        risk = self.risk()
        self.client.force_login(self.pm)
        url = reverse("audit:record_delete", args=["risk", risk.pk])
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_project_manager_deletes_through_the_post_form(self):
        risk = self.risk()
        self.client.force_login(self.pm)
        r = self.client.post(reverse("audit:record_delete", args=["risk", risk.pk]),
                             {"expected_version": str(risk.version)})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(scoped_queryset(Risk, self.pm).filter(pk=risk.pk).exists())

    def test_detail_shows_the_delete_form_only_to_managers(self):
        risk = self.risk()
        delete_url = reverse("audit:record_delete", args=["risk", risk.pk])
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get(reverse("audit:risk_detail", args=[risk.pk])), delete_url)
        self.client.force_login(self.pm)
        self.assertContains(self.client.get(reverse("audit:risk_detail", args=[risk.pk])), delete_url)

    def test_restore_needs_an_admin_and_post(self):
        risk = self.risk()
        services.delete_record(self.admin, model_key="risk", pk=risk.pk,
                               expected_version=str(risk.version))
        url = reverse("audit:record_restore", args=["risk", risk.pk])
        self.client.force_login(self.pm)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertTrue(scoped_queryset(Risk, self.admin).filter(pk=risk.pk).exists())
