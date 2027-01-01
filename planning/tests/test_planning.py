from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from audit.models import Control, Risk
from core.models import AuditEvent, ProjectMember, User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_new_project, make_org, make_project, make_user
from planning import services as planning
from planning.models import ControlAttribute, Mitigation, RiskScore, rating_for


class RatingTests(SimpleTestCase):
    def test_rating_bands(self):
        self.assertEqual(rating_for(4), "Low")
        self.assertEqual(rating_for(5), "Medium")
        self.assertEqual(rating_for(9), "Medium")
        self.assertEqual(rating_for(10), "High")
        self.assertEqual(rating_for(14), "High")
        self.assertEqual(rating_for(15), "Critical")
        self.assertIsNone(rating_for(None))

    def test_score_is_likelihood_times_impact(self):
        self.assertEqual(RiskScore(likelihood=3, impact=4).score, 12)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class PlanningSetup(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.outsider = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.org)
        self.other_project = make_new_project(self.org, "FY2027 Audit")
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.auditor, role="AUDITOR")
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.viewer, role="VIEWER")
        self.risk = Risk.objects.create(organization=self.org, project=self.project, code="R-1",
                                        title="Fraud", likelihood="High", impact="High")
        self.risk2 = Risk.objects.create(organization=self.org, project=self.project, code="R-2",
                                         title="Leak", likelihood="Low", impact="Low")
        self.control = Control.objects.create(organization=self.org, project=self.project,
                                              code="P2P-02", title="Payments")
        self.control2 = Control.objects.create(organization=self.org, project=self.project,
                                               code="P2P-04", title="Purchase orders")
        self.foreign_control = Control.objects.create(organization=self.org,
                                                      project=self.other_project,
                                                      code="X-1", title="Other")


class ScoringTests(PlanningSetup):
    def test_auditor_scores_a_risk_and_it_is_audited(self):
        score = planning.set_risk_score(self.auditor, risk_pk=self.risk.pk, likelihood=3, impact=4)
        self.assertEqual((score.score, score.rating), (12, "High"))
        self.assertTrue(AuditEvent.objects.filter(action="planning.risk_score.set").exists())

    def test_rescoring_updates_the_same_row(self):
        planning.set_risk_score(self.auditor, risk_pk=self.risk.pk, likelihood=3, impact=4)
        planning.set_risk_score(self.auditor, risk_pk=self.risk.pk, likelihood=5, impact=5)
        self.assertEqual(RiskScore.objects.filter(risk=self.risk).count(), 1)
        self.assertEqual(RiskScore.objects.get(risk=self.risk).score, 25)

    def test_out_of_range_scores_are_refused(self):
        with self.assertRaises(InvalidInput):
            planning.set_risk_score(self.auditor, risk_pk=self.risk.pk, likelihood=6, impact=2)

    def test_a_viewer_member_cannot_score(self):
        with self.assertRaises(PermissionDenied):
            planning.set_risk_score(self.viewer, risk_pk=self.risk.pk, likelihood=2, impact=2)

    def test_a_non_member_gets_404(self):
        with self.assertRaises(Http404):
            planning.set_risk_score(self.outsider, risk_pk=self.risk.pk, likelihood=2, impact=2)

    def test_another_organization_gets_404(self):
        with self.assertRaises(Http404):
            planning.set_risk_score(self.blue_admin, risk_pk=self.risk.pk, likelihood=2, impact=2)


class MitigationTests(PlanningSetup):
    def test_a_control_is_linked_to_a_risk(self):
        link = planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)
        self.assertEqual(Mitigation.objects.get(pk=link.pk).control, self.control)

    def test_linking_the_same_pair_twice_is_a_conflict(self):
        planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)
        with self.assertRaises(Conflict):
            planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)

    def test_a_control_from_another_project_is_404(self):
        with self.assertRaises(Http404):
            planning.link_mitigation(self.auditor, risk_pk=self.risk.pk,
                                     control_pk=self.foreign_control.pk)

    def test_a_malformed_control_id_is_404(self):
        with self.assertRaises(Http404):
            planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk="not-an-id")

    def test_unlinking_is_a_soft_delete(self):
        link = planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)
        planning.unlink_mitigation(self.auditor, mitigation_pk=link.pk)
        link.refresh_from_db()
        self.assertIsNotNone(link.deleted_at)

    def test_a_viewer_cannot_link(self):
        with self.assertRaises(PermissionDenied):
            planning.link_mitigation(self.viewer, risk_pk=self.risk.pk, control_pk=self.control.pk)


class MatrixTests(PlanningSetup):
    def test_a_risk_with_no_control_is_not_covered(self):
        planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)
        data = planning.matrix(self.auditor, project_pk=self.project.pk)
        covered = {row["risk"].code: row["not_covered"] for row in data["rows"]}
        self.assertEqual(covered, {"R-1": False, "R-2": True})

    def test_a_control_with_no_risk_is_listed(self):
        planning.link_mitigation(self.auditor, risk_pk=self.risk.pk, control_pk=self.control.pk)
        data = planning.matrix(self.auditor, project_pk=self.project.pk)
        self.assertEqual([c.code for c in data["controls_without_risk"]], ["P2P-04"])

    def test_the_matrix_shows_the_score_and_rating(self):
        planning.set_risk_score(self.auditor, risk_pk=self.risk.pk, likelihood=4, impact=4)
        row = next(r for r in planning.matrix(self.auditor, project_pk=self.project.pk)["rows"]
                   if r["risk"].code == "R-1")
        self.assertEqual((row["score"], row["rating"]), (16, "Critical"))

    def test_a_non_member_gets_404(self):
        with self.assertRaises(Http404):
            planning.matrix(self.outsider, project_pk=self.project.pk)


class AttributeTests(PlanningSetup):
    def add(self, position, text="Approved before payment"):
        return planning.add_control_attribute(self.auditor, control_pk=self.control.pk,
                                              position=position, text=text)

    def test_up_to_eight_attributes_are_added(self):
        for position in range(1, 9):
            self.add(position, f"Check {position}")
        self.assertEqual(ControlAttribute.objects.filter(control=self.control).count(), 8)

    def test_a_ninth_attribute_is_a_conflict(self):
        for position in range(1, 9):
            self.add(position, f"Check {position}")
        with self.assertRaises(Conflict):
            self.add(8, "One too many")

    def test_a_position_outside_one_to_eight_is_invalid(self):
        with self.assertRaises(InvalidInput):
            self.add(9)

    def test_a_repeated_position_is_a_conflict(self):
        self.add(1)
        with self.assertRaises(Conflict):
            self.add(1, "Again")

    def test_blank_text_is_invalid(self):
        with self.assertRaises(InvalidInput):
            self.add(1, "   ")


class PageTests(PlanningSetup):
    def test_an_auditor_opens_the_matrix(self):
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("planning:matrix", args=[self.project.pk]))
        self.assertEqual(r.status_code, 200)

    def test_a_non_member_gets_404_on_the_matrix(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("planning:matrix", args=[self.project.pk])).status_code, 404)

    def test_a_viewer_gets_403_when_scoring_through_the_page(self):
        self.client.force_login(self.viewer)
        r = self.client.post(reverse("planning:score_risk", args=[self.project.pk, self.risk.pk]),
                             {"likelihood": "2", "impact": "2"})
        self.assertEqual(r.status_code, 403)
