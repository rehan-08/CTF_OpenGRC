from datetime import date
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings

from audit import services
from audit.models import ControlTest, Result, Risk
from core.models import AuditEvent, Evidence, User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import (FAST_HASHERS, make_control, make_issue, make_org,
                                make_project, make_user)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuditServiceTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.kestrel)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.blue_project = make_project(self.blue)
        self.blue_control = make_control(self.blue, "BH-1")
        self.risk = Risk.objects.create(organization=self.kestrel, project=self.project,
                                        code="R-1", title="Fraud",
                                        likelihood="High", impact="High")
        self.blue_risk = Risk.objects.create(organization=self.blue, project=self.blue_project,
                                             code="R-9", title="Blue",
                                             likelihood="Low", impact="Low")

    # Objectives

    def test_auditor_creates_an_objective_and_it_is_audited(self):
        objective = services.create_objective(self.auditor, project=self.project,
                                              code="O-1", title="Pay approved vendors")
        self.assertEqual(objective.organization, self.kestrel)
        self.assertTrue(AuditEvent.objects.filter(action="audit.objective.created",
                                                  target_id=str(objective.pk)).exists())

    def test_viewer_cannot_create(self):
        with self.assertRaises(PermissionDenied):
            services.create_objective(self.viewer, project=self.project, code="O-1", title="t")

    def test_project_from_another_organization_is_404(self):
        with self.assertRaises(Http404):
            services.create_objective(self.auditor, project=self.blue_project, code="O-1", title="t")

    def test_duplicate_code_in_a_project_is_a_conflict(self):
        services.create_objective(self.auditor, project=self.project, code="O-1", title="t")
        with self.assertRaises(Conflict):
            services.create_objective(self.auditor, project=self.project, code="O-1", title="t2")

    # Risks

    def test_rating_outside_the_scale_is_invalid_and_nothing_is_saved(self):
        with self.assertRaises(InvalidInput):
            services.create_risk(self.auditor, project=self.project, code="R-2", title="t",
                                 likelihood="Extreme", impact="High")
        self.assertFalse(Risk.objects.filter(code="R-2").exists())

    def test_risk_controls_are_linked_in_the_same_save(self):
        risk = services.create_risk(self.auditor, project=self.project, code="R-2", title="t",
                                    likelihood="High", impact="High", controls=[self.control])
        self.assertEqual(list(risk.controls.all()), [self.control])

    def test_risk_owner_from_another_organization_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.create_risk(self.auditor, project=self.project, code="R-3", title="t",
                                 likelihood="High", impact="High", owner=self.blue_admin)

    def test_stale_version_is_a_conflict_and_nothing_changes(self):
        with self.assertRaises(Conflict):
            services.update_risk(self.auditor, self.risk.pk, expected_version="999",
                                 title="Changed")
        self.risk.refresh_from_db()
        self.assertEqual(self.risk.title, "Fraud")

    def test_current_version_saves_and_is_audited(self):
        services.update_risk(self.auditor, self.risk.pk,
                             expected_version=str(self.risk.version), title="Changed")
        self.risk.refresh_from_db()
        self.assertEqual(self.risk.title, "Changed")
        self.assertTrue(AuditEvent.objects.filter(action="audit.risk.updated").exists())

    def test_fields_outside_the_editable_list_are_refused(self):
        with self.assertRaises(InvalidInput):
            services.update_risk(self.auditor, self.risk.pk,
                                 expected_version=str(self.risk.version), project=self.blue_project)

    def test_another_organizations_risk_is_404_on_update(self):
        with self.assertRaises(Http404):
            services.update_risk(self.auditor, self.blue_risk.pk, expected_version="1", title="x")

    def test_business_user_cannot_update_a_risk(self):
        with self.assertRaises(PermissionDenied):
            services.update_risk(self.owner, self.risk.pk,
                                 expected_version=str(self.risk.version), title="x")

    # Control tests and samples

    def test_round_not_allowed_by_the_project_type_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.create_control_test(self.auditor, control=self.control, round="Round 9")

    def test_control_test_records_the_signed_in_tester(self):
        test = services.create_control_test(self.auditor, control=self.control, round="Round 1",
                                            result=Result.PASS)
        self.assertEqual(test.tester, self.auditor)

    def test_sample_evidence_must_be_filed_under_the_tested_control(self):
        test = services.create_control_test(self.auditor, control=self.control, round="Round 1")
        other = make_control(self.kestrel, "P2P-04")
        evidence = Evidence(organization=self.kestrel, control=other, uploaded_by=self.auditor,
                            original_filename="a.csv", sha256="a" * 64, size_bytes=1,
                            status=Evidence.Status.CLEAN)
        evidence.save()
        with self.assertRaises(InvalidInput):
            services.create_sample(self.auditor, control_test=test, evidence=evidence,
                                   sample_ref="S-1")

    # Issues and actions

    def test_issue_severity_outside_the_scale_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.create_issue(self.auditor, project=self.project, title="t", severity="Extreme")

    def test_action_under_another_organizations_issue_is_404(self):
        blue_issue = make_issue(self.blue)
        with self.assertRaises(Http404):
            services.create_action(self.auditor, issue=blue_issue, owner=self.owner,
                                   title="x", due_date=date(2026, 12, 25))

    def test_action_owner_from_another_organization_is_invalid(self):
        issue = make_issue(self.kestrel, project=self.project)
        with self.assertRaises(InvalidInput):
            services.create_action(self.auditor, issue=issue, owner=self.blue_admin,
                                   title="x", due_date=date(2026, 12, 25))

    def test_action_is_created_and_the_owner_is_emailed(self):
        issue = make_issue(self.kestrel, project=self.project)
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                action = services.create_action(self.auditor, issue=issue, owner=self.owner,
                                                title="Send form", due_date=date(2026, 12, 25))
        self.assertEqual(action.issue, issue)
        task.assert_called_once()
