import hashlib
import json

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from unittest.mock import patch

from audit.models import Action, ControlTest, Objective, Risk, Sample
from core.custom_fields import validate_definitions
from core.models import AuditEvent, Evidence, ProjectMember, User
from core.tests.helpers import (FAST_HASHERS, make_control, make_issue, make_org,
                                make_project, make_user)

CHOICE = {"key": "business_unit", "label": "Business unit", "type": "choice",
          "choices": ["AP", "Procurement"], "applies_to": ["risk", "issue"], "required": True}
NUMBER = {"key": "exposure_usd", "label": "Exposure (USD)", "type": "number",
          "applies_to": ["risk"]}


class DefinitionRulesTests(SimpleTestCase):
    def test_valid_definitions_pass(self):
        validate_definitions([CHOICE, NUMBER])

    def test_a_bad_key_is_refused(self):
        with self.assertRaises(ValidationError):
            validate_definitions([{**NUMBER, "key": "Bad Key"}])

    def test_a_choice_field_needs_choices(self):
        with self.assertRaises(ValidationError):
            validate_definitions([{**CHOICE, "choices": []}])

    def test_an_unknown_record_type_is_refused(self):
        with self.assertRaises(ValidationError):
            validate_definitions([{**NUMBER, "applies_to": ["ship"]}])

    def test_a_duplicate_key_is_refused(self):
        with self.assertRaises(ValidationError):
            validate_definitions([NUMBER, dict(NUMBER)])

    def test_a_definition_that_is_not_an_object_is_refused(self):
        with self.assertRaises(ValidationError):
            validate_definitions(["risk"])


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuditExtensionTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.kestrel)
        ProjectMember.objects.create(organization=self.kestrel, project=self.project,
                                     user=self.auditor, role="AUDITOR")
        self.project_type = self.project.project_type
        self.project_type.custom_fields = [CHOICE, NUMBER]
        self.project_type.save()
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.owner)

    def evidence(self, control, name):
        ev = Evidence(organization=self.kestrel, control=control, uploaded_by=self.auditor,
                      original_filename=f"{name}.csv",
                      sha256=hashlib.sha256(name.encode()).hexdigest(), size_bytes=1,
                      status=Evidence.Status.CLEAN, detected_type="csv")
        ev.save()
        return ev

    def risk_data(self, **changes):
        data = {"project": self.project.pk, "code": "R-1", "title": "Duplicate payments",
                "description": "", "likelihood": "High", "impact": "High", "owner": ""}
        data.update(changes)
        return data

    def project_type_data(self, **changes):
        data = {"name": "Audit", "code": "audit", "control_label": "Control",
                "rating_scale": json.dumps(["Low", "Medium", "High"]),
                "testing_rounds": json.dumps(["Round 1", "Round 2"]),
                "labels": json.dumps({"risk": "Hazard"}),
                "custom_fields": json.dumps([CHOICE]),
                "expected_version": str(self.project_type.version)}
        data.update(changes)
        return data

    # Objectives

    def test_auditor_creates_an_objective_and_it_is_audited(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:objective_create"), {
            "project": self.project.pk, "code": "O-1", "title": "Pay approved vendors only",
            "description": ""})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Objective.objects.filter(code="O-1", organization=self.kestrel).exists())
        self.assertTrue(AuditEvent.objects.filter(action="audit.objective.created").exists())

    def test_viewer_cannot_create_an_objective(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("audit:objective_create")).status_code, 403)

    def test_duplicate_objective_code_is_refused(self):
        self.client.force_login(self.auditor)
        data = {"project": self.project.pk, "code": "O-1", "title": "t", "description": ""}
        self.client.post(reverse("audit:objective_create"), data)
        r = self.client.post(reverse("audit:objective_create"), data)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "already exists")
        self.assertEqual(Objective.objects.filter(code="O-1").count(), 1)

    def test_another_organizations_objective_is_not_found(self):
        blue_objective = Objective.objects.create(
            organization=self.blue, project=make_project(self.blue), code="O-9", title="Blue")
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:objective_detail", args=[blue_objective.pk]))
        self.assertEqual(r.status_code, 404)

    def test_business_user_cannot_list_objectives(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("audit:objective_list")).status_code, 403)

    # Samples

    def test_sample_evidence_must_come_from_the_tested_control(self):
        self.client.force_login(self.auditor)
        test = ControlTest.objects.create(organization=self.kestrel, control=self.control,
                                          round="Round 1", tester=self.auditor)
        wrong = self.evidence(self.other_control, "wrong")
        right = self.evidence(self.control, "right")
        base = {"control_test": test.pk, "sample_ref": "S-1", "result": "PASS", "notes": ""}
        r = self.client.post(reverse("audit:sample_create"), {**base, "evidence": wrong.pk})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Sample.objects.exists())
        r = self.client.post(reverse("audit:sample_create"), {**base, "evidence": right.pk})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Sample.objects.filter(sample_ref="S-1").exists())

    # Actions

    def test_action_is_created_under_the_issue_and_the_owner_is_emailed(self):
        self.client.force_login(self.auditor)
        issue = make_issue(self.kestrel, project=self.project)
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(reverse("audit:action_create"), {
                    "issue": issue.pk, "owner": self.owner.pk,
                    "title": "Send the callback form", "due_date": "2026-12-31"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Action.objects.get().issue, issue)
        task.assert_called_once()

    # Custom fields

    def test_risk_form_shows_the_project_type_custom_fields(self):
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:risk_create") + f"?project={self.project.pk}")
        self.assertContains(r, 'name="cf_business_unit"')
        self.assertContains(r, 'name="cf_exposure_usd"')

    def test_objective_form_does_not_show_risk_only_fields(self):
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("audit:objective_create") + f"?project={self.project.pk}")
        self.assertNotContains(r, 'name="cf_business_unit"')

    def test_required_custom_field_must_be_answered(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"), self.risk_data())
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Risk.objects.filter(code="R-1").exists())

    def test_custom_answers_are_stored_on_the_record(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"),
                             self.risk_data(cf_business_unit="AP", cf_exposure_usd="12500.50"))
        self.assertEqual(r.status_code, 302)
        risk = Risk.objects.get(code="R-1")
        self.assertEqual(risk.custom_values["business_unit"], "AP")
        self.assertEqual(float(risk.custom_values["exposure_usd"]), 12500.5)

    def test_choice_outside_the_list_is_refused(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("audit:risk_create"),
                             self.risk_data(cf_business_unit="Finance"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Risk.objects.filter(code="R-1").exists())

    # Project types (edited in the app by the admin)

    def test_admin_edits_labels_and_custom_fields(self):
        self.client.force_login(self.admin)
        url = reverse("audit:project_type_edit", args=[self.project_type.pk])
        r = self.client.post(url, self.project_type_data())
        self.assertEqual(r.status_code, 302)
        self.project_type.refresh_from_db()
        self.assertEqual(self.project_type.label("risk"), "Hazard")
        self.assertEqual(self.project_type.label("issue"), "Issue")
        self.assertEqual(self.project_type.custom_fields, [CHOICE])
        self.assertTrue(AuditEvent.objects.filter(action="audit.project_type.updated").exists())

    def test_auditor_cannot_edit_project_types(self):
        self.client.force_login(self.auditor)
        url = reverse("audit:project_type_edit", args=[self.project_type.pk])
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_another_organizations_admin_gets_not_found(self):
        self.client.force_login(self.blue_admin)
        url = reverse("audit:project_type_edit", args=[self.project_type.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_invalid_custom_field_key_is_refused_and_nothing_changes(self):
        self.client.force_login(self.admin)
        bad = json.dumps([{**CHOICE, "key": "Bad Key"}])
        url = reverse("audit:project_type_edit", args=[self.project_type.pk])
        r = self.client.post(url, self.project_type_data(custom_fields=bad))
        self.assertEqual(r.status_code, 200)
        self.project_type.refresh_from_db()
        self.assertEqual(self.project_type.custom_fields, [CHOICE, NUMBER])

    def test_unknown_record_type_in_labels_is_refused(self):
        self.client.force_login(self.admin)
        url = reverse("audit:project_type_edit", args=[self.project_type.pk])
        r = self.client.post(url, self.project_type_data(labels=json.dumps({"ship": "x"})))
        self.assertEqual(r.status_code, 200)

    # Report uses the labels

    def test_report_uses_the_project_type_label(self):
        self.project_type.labels = {"risk": "Hazard"}
        self.project_type.save()
        Risk.objects.create(organization=self.kestrel, project=self.project, code="R-9",
                            title="Vendor fraud", likelihood="High", impact="High")
        self.client.force_login(self.auditor)
        body = self.client.get(reverse("audit:report")).content.decode()
        self.assertIn("Hazard", body)
