import hashlib
import os

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Evidence, User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user
from evidence.checks import MAX_BYTES

IN_MEMORY = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CSV_TEXT = "record_id,amount\nP2P-02-001,1250.00\nP2P-02-002,780.50\n"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, STORAGES=IN_MEMORY)
class EvidenceUploadTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.own_control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.other_owner)
        self.blue_control = make_control(self.blue, "BH-AP-01")

    def url(self, control):
        return reverse("evidence:upload", args=[control.pk])

    def post(self, control, name, data):
        return self.client.post(self.url(control), {"file": SimpleUploadedFile(name, data)})

    def stored(self):
        return Evidence.objects.count()

    def test_auditor_upload_is_stored_with_hash_and_unchanged_text(self):
        self.client.force_login(self.auditor)
        data = CSV_TEXT.encode("utf-8")
        r = self.post(self.own_control, "bank_changes.csv", data)
        self.assertEqual(r.status_code, 302)
        ev = Evidence.objects.get()
        self.assertEqual(ev.status, Evidence.Status.CLEAN)
        self.assertEqual(ev.detected_type, "csv")
        self.assertEqual(ev.extracted_text, CSV_TEXT)
        self.assertEqual(ev.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(ev.size_bytes, len(data))
        self.assertFalse(ev.type_mismatch)

    def test_stored_file_name_has_no_extension_and_ignores_the_original_name(self):
        self.client.force_login(self.auditor)
        self.post(self.own_control, "../../payments.csv", CSV_TEXT.encode("utf-8"))
        ev = Evidence.objects.get()
        self.assertNotIn(".", os.path.basename(ev.file.name))
        self.assertEqual(ev.original_filename, "payments.csv")

    def test_renamed_executable_is_refused_and_nothing_is_stored(self):
        self.client.force_login(self.auditor)
        r = self.post(self.own_control, "invoice.pdf", b"MZ\x90\x00\x03\x00\x00\x00\xff\xff")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "not allowed")
        self.assertEqual(self.stored(), 0)

    def test_oversize_file_is_refused_and_nothing_is_stored(self):
        self.client.force_login(self.auditor)
        r = self.post(self.own_control, "big.pdf", b"%PDF-" + b"0" * MAX_BYTES)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "larger than 10 MB")
        self.assertEqual(self.stored(), 0)

    def test_empty_upload_is_refused(self):
        self.client.force_login(self.auditor)
        r = self.post(self.own_control, "empty.csv", b"")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.stored(), 0)

    def test_mismatched_extension_is_accepted_and_flagged(self):
        self.client.force_login(self.auditor)
        r = self.post(self.own_control, "payments.pdf", CSV_TEXT.encode("utf-8"))
        self.assertEqual(r.status_code, 302)
        ev = Evidence.objects.get()
        self.assertEqual(ev.detected_type, "csv")
        self.assertTrue(ev.type_mismatch)

    def test_business_user_can_upload_to_own_control(self):
        self.client.force_login(self.owner)
        r = self.post(self.own_control, "bank.csv", CSV_TEXT.encode("utf-8"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.stored(), 1)

    def test_business_user_gets_not_found_on_another_owners_control(self):
        self.client.force_login(self.owner)
        r = self.post(self.other_control, "bank.csv", CSV_TEXT.encode("utf-8"))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.stored(), 0)

    def test_viewer_is_forbidden_on_get_and_post(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.url(self.own_control)).status_code, 403)
        self.assertEqual(self.post(self.own_control, "x.csv", CSV_TEXT.encode()).status_code, 403)
        self.assertEqual(self.stored(), 0)

    def test_anonymous_user_is_sent_to_login(self):
        r = self.client.post(self.url(self.own_control), {"file": SimpleUploadedFile("x.csv", b"a,b\n1,2\n")})
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])
        self.assertEqual(self.stored(), 0)

    def test_other_organization_control_is_not_found(self):
        self.client.force_login(self.auditor)
        r = self.post(self.blue_control, "x.csv", CSV_TEXT.encode("utf-8"))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.stored(), 0)

    def test_get_shows_the_upload_form(self):
        self.client.force_login(self.auditor)
        r = self.client.get(self.url(self.own_control))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'type="file"')
