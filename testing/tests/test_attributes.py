import hashlib

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings

from audit import services as audit
from audit.models import Control, Result
from core.models import Evidence, ProjectMember, User
from core.services.errors import InvalidInput
from core.tests.helpers import FAST_HASHERS, make_org, make_project, make_user
from planning import services as planning
from testing import services as testing
from testing.models import SignOff


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AttributeResultTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.outsider = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.org)
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.auditor, role="AUDITOR")
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.viewer, role="VIEWER")
        self.control = Control.objects.create(organization=self.org, project=self.project,
                                              code="P2P-02", title="Payments")
        self.other_control = Control.objects.create(organization=self.org, project=self.project,
                                                    code="P2P-04", title="Orders")
        self.control_test = audit.create_control_test(self.auditor, control=self.control,
                                                      round="Round 1", result=Result.FAIL)
        evidence = Evidence(organization=self.org, control=self.control, uploaded_by=self.auditor,
                            original_filename="payments.csv",
                            sha256=hashlib.sha256(b"x").hexdigest(), size_bytes=1,
                            status=Evidence.Status.CLEAN)
        evidence.save()
        self.sample = audit.create_sample(self.auditor, control_test=self.control_test,
                                          evidence=evidence, sample_ref="S-1",
                                          result=Result.NOT_TESTED)
        self.a1 = planning.add_control_attribute(self.auditor, control_pk=self.control.pk,
                                                 position=1, text="Approved before payment")
        self.a2 = planning.add_control_attribute(self.auditor, control_pk=self.control.pk,
                                                 position=2, text="Vendor on the list")

    def record(self, user, attribute, result, note=""):
        return testing.record_attribute_result(user, sample_pk=self.sample.pk,
                                               attribute_pk=attribute.pk, result=result, note=note)

    def overall(self):
        return testing.sample_overall(self.auditor, sample_pk=self.sample.pk)

    def test_every_attribute_passing_makes_the_sample_pass(self):
        self.record(self.auditor, self.a1, "PASS")
        self.record(self.auditor, self.a2, "PASS")
        self.assertEqual(self.overall(), "PASS")

    def test_one_exception_makes_the_sample_fail(self):
        self.record(self.auditor, self.a1, "PASS")
        self.record(self.auditor, self.a2, "FAIL", note="Vendor not on the list")
        self.assertEqual(self.overall(), "FAIL")

    def test_not_applicable_with_a_pass_still_passes(self):
        self.record(self.auditor, self.a1, "PASS")
        self.record(self.auditor, self.a2, "NOT_APPLICABLE", note="No vendor change this period")
        self.assertEqual(self.overall(), "PASS")

    def test_a_sample_with_an_attribute_left_unrecorded_is_not_tested(self):
        self.record(self.auditor, self.a1, "PASS")
        self.assertEqual(self.overall(), "NOT_TESTED")

    def test_an_exception_needs_a_note(self):
        with self.assertRaises(InvalidInput):
            self.record(self.auditor, self.a2, "FAIL", note="  ")

    def test_an_unknown_result_is_refused(self):
        with self.assertRaises(InvalidInput):
            self.record(self.auditor, self.a1, "MAYBE")

    def test_recording_again_replaces_the_same_row(self):
        self.record(self.auditor, self.a1, "PASS")
        self.record(self.auditor, self.a1, "FAIL", note="Approval dated after payment")
        from testing.models import SampleAttributeResult
        self.assertEqual(SampleAttributeResult.objects.filter(sample=self.sample,
                                                              attribute=self.a1).count(), 1)
        self.assertEqual(self.overall(), "FAIL")

    def test_recording_a_result_voids_both_sign_offs(self):
        self.record(self.auditor, self.a1, "PASS")
        testing.sign_off_preparer(self.auditor, self.control_test.pk,
                                  expected_version=str(self.control_test.version))
        self.assertEqual(SignOff.objects.filter(control_test=self.control_test).count(), 1)
        self.record(self.auditor, self.a2, "PASS")
        self.assertEqual(SignOff.objects.filter(control_test=self.control_test).count(), 0)

    def test_a_viewer_cannot_record_a_result(self):
        with self.assertRaises(PermissionDenied):
            self.record(self.viewer, self.a1, "PASS")

    def test_a_non_member_gets_404(self):
        with self.assertRaises(Http404):
            self.record(self.outsider, self.a1, "PASS")

    def test_another_organization_gets_404(self):
        with self.assertRaises(Http404):
            self.record(self.blue_admin, self.a1, "PASS")

    def test_an_attribute_of_another_control_is_404(self):
        foreign = planning.add_control_attribute(self.auditor, control_pk=self.other_control.pk,
                                                 position=1, text="Other control check")
        with self.assertRaises(Http404):
            self.record(self.auditor, foreign, "PASS")
