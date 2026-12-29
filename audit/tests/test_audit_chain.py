import hashlib
from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.models import Control, Evidence, User
from core.tests.helpers import make_action, make_control, make_issue, make_org, make_project, make_user


class AuditChainTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.other = make_org("blue-heron")
        self.project = make_project(self.org)
        self.other_project = make_project(self.other)
        self.user = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_user = make_user(self.other, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.org, "P2P-02", owner=self.owner)

    def evidence(self, control, name):
        ev = Evidence(
            organization=control.organization, control=control, uploaded_by=self.user,
            original_filename=f"{name}.csv", sha256=hashlib.sha256(name.encode()).hexdigest(),
            size_bytes=1, status=Evidence.Status.CLEAN,
        )
        ev.save()
        return ev

    def test_objective_from_another_organization_is_refused(self):
        with self.assertRaises(ValueError):
            Objective(organization=self.org, project=self.other_project, code="O-1", title="t").save()

    def test_risk_rating_outside_the_scale_is_refused(self):
        with self.assertRaises(ValidationError):
            Risk(organization=self.org, project=self.project, code="R-1", title="t",
                 likelihood="Extreme", impact="High").save()

    def test_risk_objective_from_another_project_is_refused(self):
        objective = Objective.objects.create(organization=self.org, project=self.project,
                                             code="O-1", title="t")
        second = make_project(self.org, "FY2027 Audit")
        with self.assertRaises(ValidationError):
            Risk(organization=self.org, project=second, objective=objective, code="R-1",
                 title="t", likelihood="High", impact="High").save()

    def test_control_test_round_must_be_allowed_by_the_project_type(self):
        with self.assertRaises(ValidationError):
            ControlTest(organization=self.org, control=self.control, round="Round 9",
                        tester=self.user).save()

    def test_only_one_live_test_per_round_per_control(self):
        ControlTest.objects.create(organization=self.org, control=self.control,
                                   round="Round 1", tester=self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ControlTest.objects.create(organization=self.org, control=self.control,
                                       round="Round 1", tester=self.user)

    def test_sample_evidence_must_be_filed_under_the_tested_control(self):
        other_control = make_control(self.org, "P2P-04")
        test = ControlTest.objects.create(organization=self.org, control=self.control,
                                          round="Round 1", tester=self.user)
        with self.assertRaises(ValidationError):
            Sample(organization=self.org, control_test=test,
                   evidence=self.evidence(other_control, "wrong"), sample_ref="S-1").save()

    def test_sample_evidence_from_another_organization_is_refused(self):
        blue_control = make_control(self.other, "BH-1")
        test = ControlTest.objects.create(organization=self.org, control=self.control,
                                          round="Round 1", tester=self.user)
        with self.assertRaises(ValueError):
            Sample(organization=self.org, control_test=test,
                   evidence=self.evidence(blue_control, "blue"), sample_ref="S-1").save()

    def test_issue_control_must_belong_to_the_same_project(self):
        second = make_project(self.org, "FY2027 Audit")
        other_project_control = Control.objects.create(
            organization=self.org, project=second, code="X-1", title="t")
        with self.assertRaises(ValidationError):
            Issue(organization=self.org, project=self.project, control=other_project_control,
                  title="t", severity="High").save()

    def test_issue_severity_outside_the_scale_is_refused(self):
        with self.assertRaises(ValidationError):
            Issue(organization=self.org, project=self.project, title="t", severity="Extreme").save()

    def test_action_under_another_organizations_issue_is_refused(self):
        blue_issue = make_issue(self.other)
        with self.assertRaises(ValueError):
            Action(organization=self.org, issue=blue_issue, owner=self.owner,
                   title="x", due_date=date(2026, 12, 25)).save()

    def test_action_owner_from_another_organization_is_refused(self):
        issue = make_issue(self.org)
        with self.assertRaises(ValueError):
            Action(organization=self.org, issue=issue, owner=self.other_user,
                   title="x", due_date=date(2026, 12, 25)).save()

    def test_action_is_saved_under_its_issue(self):
        issue = make_issue(self.org)
        action = make_action(organization=self.org, owner=self.owner, title="Callback",
                             due_date=date(2026, 12, 25), issue=issue)
        self.assertEqual(Action.objects.get(pk=action.pk).issue, issue)
