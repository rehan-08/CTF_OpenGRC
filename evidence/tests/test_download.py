import hashlib
import uuid

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Evidence, User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user, join_project, make_project

IN_MEMORY = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
CSV = b"a,b\n1,2\n"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, STORAGES=IN_MEMORY)
class EvidenceDownloadTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.own = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.others = make_control(self.kestrel, "P2P-04", owner=self.other_owner)
        self.blue_control = make_control(self.blue, "BH-AP-01", owner=self.blue_admin)
        join_project(self.auditor, make_project(self.kestrel))

    def make_evidence(self, control, *, name="scan.png", detected="png",
                      status=Evidence.Status.CLEAN, data=PNG):
        digest = hashlib.sha256(data + name.encode() + detected.encode() + status.encode()).hexdigest()
        uploader = self.auditor if control.organization_id == self.kestrel.pk else self.blue_admin
        ev = Evidence(
            organization=control.organization, control=control, uploaded_by=uploader,
            original_filename=name, sha256=digest, size_bytes=len(data),
            status=status, detected_type=detected,
        )
        ev.file.save(uuid.uuid4().hex, ContentFile(data), save=False)
        ev.save()
        return ev

    def url(self, ev):
        return reverse("evidence:file", args=[ev.pk])

    def test_auditor_gets_png_inline_with_security_headers(self):
        ev = self.make_evidence(self.own)
        self.client.force_login(self.auditor)
        r = self.client.get(self.url(ev))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/png")
        self.assertTrue(r["Content-Disposition"].startswith("inline;"))
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Content-Security-Policy"], "default-src 'none'; sandbox")
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertEqual(b"".join(r.streaming_content), PNG)

    def test_csv_is_an_attachment_with_its_own_type(self):
        ev = self.make_evidence(self.own, name="bank.csv", detected="csv", data=CSV)
        self.client.force_login(self.auditor)
        r = self.client.get(self.url(ev))
        self.assertTrue(r["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")

    def test_type_comes_from_detection_not_from_the_name(self):
        ev = self.make_evidence(self.own, name="photo.png", detected="csv", data=CSV)
        self.client.force_login(self.auditor)
        r = self.client.get(self.url(ev))
        self.assertTrue(r["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")

    def test_file_name_is_reduced_to_safe_characters(self):
        ev = self.make_evidence(self.own, name="../../x y.png")
        self.client.force_login(self.auditor)
        r = self.client.get(self.url(ev))
        disposition = r["Content-Disposition"]
        self.assertNotIn("/", disposition)
        self.assertIn("x_y.png", disposition)

    def test_pending_and_rejected_evidence_is_not_served(self):
        self.client.force_login(self.auditor)
        for status in (Evidence.Status.PENDING, Evidence.Status.REJECTED):
            with self.subTest(status=status):
                ev = self.make_evidence(self.own, name=f"{status}.png", status=status)
                self.assertEqual(self.client.get(self.url(ev)).status_code, 404)

    def test_viewer_can_read_any_control_in_own_organization(self):
        join_project(self.viewer, make_project(self.kestrel), role="VIEWER")
        ev = self.make_evidence(self.others)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.url(ev)).status_code, 200)

    def test_business_user_reads_own_control_and_gets_404_on_another_owners(self):
        mine = self.make_evidence(self.own)
        theirs = self.make_evidence(self.others, name="theirs.png")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url(mine)).status_code, 200)
        self.assertEqual(self.client.get(self.url(theirs)).status_code, 404)

    def test_other_organization_file_is_not_found(self):
        blue_file = self.make_evidence(self.blue_control, name="blue.png")
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(self.url(blue_file)).status_code, 404)
        kestrel_file = self.make_evidence(self.own, name="kestrel.png")
        self.client.force_login(self.blue_admin)
        self.assertEqual(self.client.get(self.url(kestrel_file)).status_code, 404)

    def test_anonymous_user_is_sent_to_login(self):
        ev = self.make_evidence(self.own)
        r = self.client.get(self.url(ev))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])
