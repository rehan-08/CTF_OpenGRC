from django.test import TestCase, override_settings
from django.urls import reverse


class RequestSizeLimitTests(TestCase):
    @override_settings(MAX_REQUEST_BYTES=1024)
    def test_declared_body_over_the_limit_is_refused_before_the_view(self):
        r = self.client.post(
            reverse("accounts:login"), data=b"x" * 10,
            content_type="application/octet-stream", CONTENT_LENGTH="4096",
        )
        self.assertEqual(r.status_code, 413)

    @override_settings(MAX_REQUEST_BYTES=1024)
    def test_small_request_reaches_the_view(self):
        r = self.client.post(reverse("accounts:login"), {"email": "", "password": ""})
        self.assertEqual(r.status_code, 200)

    def test_default_limit_refuses_an_eleven_megabyte_body(self):
        r = self.client.post(
            reverse("accounts:login"), data=b"x", content_type="application/octet-stream",
            CONTENT_LENGTH=str(11 * 1024 * 1024),
        )
        self.assertEqual(r.status_code, 413)

    def test_non_numeric_length_is_a_bad_request(self):
        r = self.client.post(
            reverse("accounts:login"), data=b"x", content_type="application/octet-stream",
            CONTENT_LENGTH="abc",
        )
        self.assertEqual(r.status_code, 400)
