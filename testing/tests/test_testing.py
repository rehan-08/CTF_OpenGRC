import hashlib

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse

from audit import services as audit
from audit.models import Issue, Result
from core.models import AuditEvent, Evidence, User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_project, make_user
from testing import services
from testing.models import ReviewNote, SignOff


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class TestingSetup(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.pm = make_user(self.org, "marcus@kestrel.example", User.Role.PROJECT_MANAGER)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.org, "P2P-02", owner=self.owner)
        self.test = audit.create_control_test(self.auditor, control=self.control,
                                              round="Round 1", result=Result.FAIL)

    def evidence(self, name):
        ev = Evidence(organization=self.org, control=self.control, uploaded_by=self.auditor,
                      original_filename=name, sha256=hashlib.sha256(name.encode()).hexdigest(),
                      size_bytes=1, status=Evidence.Status.CLEAN)
        ev.save()
        return ev


class PlanTests(TestingSetup):
    def test_default_sample_size_comes_from_the_frequency(self):
        plan = services.plan_test(self.auditor, self.test.pk, frequency="DAILY")
        self.assertEqual(plan.sample_size, 25)

    def test_changing_the_default_needs_a_reason(self):
        with self.assertRaises(InvalidInput):
            services.plan_test(self.auditor, self.test.pk, frequency="DAILY", sample_size=10)
        plan = services.plan_test(self.auditor, self.test.pk, frequency="DAILY",
                                  sample_size=10, reason="Low volume this year")
        self.assertEqual(plan.sample_size, 10)

    def test_a_test_is_planned_once(self):
        services.plan_test(self.auditor, self.test.pk, frequency="MONTHLY")
        with self.assertRaises(Conflict):
            services.plan_test(self.auditor, self.test.pk, frequency="MONTHLY")

    def test_viewer_cannot_plan(self):
        with self.assertRaises(PermissionDenied):
            services.plan_test(self.viewer, self.test.pk, frequency="MONTHLY")

    def test_another_organizations_test_is_404(self):
        with self.assertRaises(Http404):
            services.plan_test(self.blue_admin, self.test.pk, frequency="MONTHLY")

    def test_resize_is_audited_with_the_reason(self):
        plan = services.plan_test(self.auditor, self.test.pk, frequency="MONTHLY")
        services.change_sample_size(self.auditor, self.test.pk, expected_version=str(plan.version),
                                    sample_size=4, reason="Higher risk this period")
        event = AuditEvent.objects.get(action="audit.test_plan.updated")
        self.assertEqual(event.details["reason"], "Higher risk this period")
        self.assertEqual(event.details["changes"]["sample_size"], {"old": "2", "new": "4"})


class SignOffTests(TestingSetup):
    def test_preparer_needs_a_result(self):
        untested = audit.create_control_test(self.auditor, control=self.control, round="Round 2")
        with self.assertRaises(Conflict):
            services.sign_off_preparer(self.auditor, untested.pk, expected_version=str(untested.version))

    def test_preparer_signs_once(self):
        services.sign_off_preparer(self.auditor, self.test.pk, expected_version=str(self.test.version))
        with self.assertRaises(Conflict):
            services.sign_off_preparer(self.auditor, self.test.pk, expected_version=str(self.test.version))

    def test_nobody_reviews_their_own_preparer_work(self):
        services.sign_off_preparer(self.pm, self.test.pk, expected_version=str(self.test.version))
        with self.assertRaises(PermissionDenied):
            services.sign_off_reviewer(self.pm, self.test.pk, expected_version=str(self.test.version))

    def test_a_different_reviewer_signs(self):
        services.sign_off_preparer(self.auditor, self.test.pk, expected_version=str(self.test.version))
        services.sign_off_reviewer(self.admin, self.test.pk, expected_version=str(self.test.version))
        self.assertTrue(SignOff.objects.filter(role=SignOff.Role.REVIEWER).exists())

    def test_an_auditor_cannot_review(self):
        services.sign_off_preparer(self.pm, self.test.pk, expected_version=str(self.test.version))
        with self.assertRaises(PermissionDenied):
            services.sign_off_reviewer(self.auditor, self.test.pk, expected_version=str(self.test.version))

    def test_reviewer_must_come_after_the_preparer(self):
        with self.assertRaises(Conflict):
            services.sign_off_reviewer(self.admin, self.test.pk, expected_version=str(self.test.version))

    def test_an_open_review_note_blocks_the_reviewer(self):
        services.sign_off_preparer(self.auditor, self.test.pk, expected_version=str(self.test.version))
        services.add_review_note(self.auditor, self.test.pk, expected_version=str(self.test.version),
                                 text="Check the bank change date")
        with self.assertRaises(Conflict):
            services.sign_off_reviewer(self.admin, self.test.pk, expected_version=str(self.test.version))
        note = ReviewNote.objects.get()
        services.close_review_note(self.admin, note.pk, expected_version=str(note.version))
        services.sign_off_reviewer(self.admin, self.test.pk, expected_version=str(self.test.version))
        self.assertTrue(SignOff.objects.filter(role=SignOff.Role.REVIEWER).exists())

    def test_an_empty_review_note_is_refused(self):
        with self.assertRaises(InvalidInput):
            services.add_review_note(self.auditor, self.test.pk,
                                     expected_version=str(self.test.version), text="   ")

    def test_editing_the_result_voids_both_sign_offs(self):
        services.sign_off_preparer(self.auditor, self.test.pk, expected_version=str(self.test.version))
        services.sign_off_reviewer(self.admin, self.test.pk, expected_version=str(self.test.version))
        audit.update_control_test(self.auditor, self.test.pk,
                                  expected_version=str(self.test.version), result=Result.PASS)
        self.assertEqual(SignOff.objects.filter(control_test=self.test).count(), 0)
        self.assertTrue(SignOff.all_objects.filter(control_test=self.test).exists())  # kept in history


class IssueFromTestTests(TestingSetup):
    def test_an_issue_is_raised_only_from_a_failed_test(self):
        passing = audit.create_control_test(self.auditor, control=self.control,
                                            round="Round 2", result=Result.PASS)
        with self.assertRaises(Conflict):
            services.create_issue_from_test(self.auditor, passing.pk, title="x", severity="High")

    def test_the_issue_is_a_draft_linked_to_the_failed_test(self):
        issue = services.create_issue_from_test(self.auditor, self.test.pk,
                                                title="Callback missing", severity="High")
        self.assertEqual(issue.status, Issue.Status.DRAFT)
        self.assertEqual(issue.control_test, self.test)
        self.assertEqual(issue.project, self.control.project)

    def test_another_organizations_test_is_404(self):
        with self.assertRaises(Http404):
            services.create_issue_from_test(self.blue_admin, self.test.pk,
                                            title="x", severity="High")


class ProgressAndWorkTests(TestingSetup):
    def test_progress_counts_recorded_passed_and_exceptions(self):
        services.plan_test(self.auditor, self.test.pk, frequency="DAILY")
        audit.create_sample(self.auditor, control_test=self.test, evidence=self.evidence("a.csv"),
                            sample_ref="S-1", result=Result.PASS)
        audit.create_sample(self.auditor, control_test=self.test, evidence=self.evidence("b.csv"),
                            sample_ref="S-2", result=Result.FAIL)
        progress = services.sample_progress(self.auditor, self.test.pk)
        self.assertEqual((progress["recorded"], progress["passed"],
                          progress["exceptions"], progress["remaining"]), (2, 1, 1, 23))

    def test_my_work_lists_the_test_waiting_for_a_preparer(self):
        steps = [row["step"] for row in services.my_work(self.auditor)]
        self.assertIn("Sign as preparer", steps)


class PageTests(TestingSetup):
    def test_auditor_opens_the_workspace(self):
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("testing:workspace", args=[self.test.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Raise an issue")

    def test_business_user_gets_403_on_the_workspace(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("testing:workspace", args=[self.test.pk])).status_code, 403)

    def test_another_organization_gets_404(self):
        self.client.force_login(self.blue_admin)
        self.assertEqual(self.client.get(reverse("testing:workspace", args=[self.test.pk])).status_code, 404)

    def test_viewer_cannot_sign_through_the_page(self):
        self.client.force_login(self.viewer)
        r = self.client.post(reverse("testing:sign_preparer", args=[self.test.pk]),
                             {"expected_version": str(self.test.version)})
        self.assertEqual(r.status_code, 403)

    def test_auditor_signs_as_preparer_through_the_page(self):
        self.client.force_login(self.auditor)
        r = self.client.post(reverse("testing:sign_preparer", args=[self.test.pk]),
                             {"expected_version": str(self.test.version)})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(SignOff.objects.filter(role=SignOff.Role.PREPARER).exists())


class OperationsTests(TestingSetup):
    def test_liveness_is_public(self):
        self.assertEqual(self.client.get("/health/live/").status_code, 200)

    def test_readiness_reports_each_check(self):
        r = self.client.get("/health/ready/")
        self.assertIn(r.status_code, (200, 503))
        self.assertIn("user_filter", r.json()["checks"])

    def test_my_profile_shows_the_signed_in_user(self):
        self.client.force_login(self.viewer)
        r = self.client.get("/users/me/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "ben@kestrel.example")
