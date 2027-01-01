from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Evidence, User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user

IN_MEMORY = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CSV = b"record_id,amount\nP2P-02-001,1250.00\n"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS, STORAGES=IN_MEMORY)
class DuplicateEvidenceTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.control = make_control(self.org, "P2P-02")
        self.other_control = make_control(self.org, "P2P-04")

    def upload(self, control):
        return self.client.post(
            reverse("evidence:upload", args=[control.pk]),
            {"file": SimpleUploadedFile("bank.csv", CSV)},
        )

    def test_same_file_twice_on_one_control_is_refused_the_second_time(self):
        self.client.force_login(self.auditor)
        first = self.upload(self.control)
        second = self.upload(self.control)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 200)
        self.assertContains(second, "already uploaded")
        self.assertEqual(Evidence.objects.count(), 1)

    def test_same_file_on_a_different_control_is_allowed(self):
        self.client.force_login(self.auditor)
        self.upload(self.control)
        self.upload(self.other_control)
        self.assertEqual(Evidence.objects.count(), 2)
