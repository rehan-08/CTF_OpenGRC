import hashlib

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings

from core.models import AuditEvent, User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user
from evidence import services
from evidence.checks import MAX_BYTES

IN_MEMORY = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CSV = b"record_id,amount\nP2P-02-001,1250.00\n"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, STORAGES=IN_MEMORY)
class EvidenceServiceTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.other_owner)

    def test_auditor_stores_a_checked_file_and_it_is_audited(self):
        evidence = services.store_evidence(self.auditor, control_pk=self.control.pk,
                                           name="bank.csv", data=CSV)
        self.assertEqual(evidence.detected_type, "csv")
        self.assertEqual(evidence.sha256, hashlib.sha256(CSV).hexdigest())
        self.assertTrue(AuditEvent.objects.filter(action="evidence.uploaded").exists())

    def test_another_organizations_control_is_404(self):
        with self.assertRaises(Http404):
            services.store_evidence(self.blue_admin, control_pk=self.control.pk,
                                    name="bank.csv", data=CSV)

    def test_viewer_is_forbidden(self):
        with self.assertRaises(PermissionDenied):
            services.store_evidence(self.viewer, control_pk=self.control.pk,
                                    name="bank.csv", data=CSV)

    def test_business_user_gets_404_on_another_owners_control_for_the_page_and_upload(self):
        with self.assertRaises(Http404):
            services.control_for_upload(self.owner, self.other_control.pk)
        with self.assertRaises(Http404):
            services.store_evidence(self.owner, control_pk=self.other_control.pk,
                                    name="bank.csv", data=CSV)

    def test_renamed_executable_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.store_evidence(self.auditor, control_pk=self.control.pk, name="invoice.pdf",
                                    data=b"MZ\x90\x00\x03\x00\x00\x00\xff\xff")

    def test_same_file_twice_on_one_control_is_a_conflict(self):
        services.store_evidence(self.auditor, control_pk=self.control.pk, name="bank.csv", data=CSV)
        with self.assertRaises(Conflict):
            services.store_evidence(self.auditor, control_pk=self.control.pk,
                                    name="bank.csv", data=CSV)

    def test_oversize_file_is_invalid(self):
        with self.assertRaises(InvalidInput):
            services.store_evidence(self.auditor, control_pk=self.control.pk, name="big.csv",
                                    data=b"a" * (MAX_BYTES + 1))
