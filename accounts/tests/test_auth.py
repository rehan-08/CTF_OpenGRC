from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.views import GENERIC_LOGIN_ERROR
from core.models import User
from core.tests.helpers import FAST_HASHERS, PASSWORD, make_org, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class LoginTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.user = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.url = reverse("accounts:login")

    def post(self, email, password):
        return self.client.post(self.url, {"email": email, "password": password})

    def signed_in(self):
        return "_auth_user_id" in self.client.session

    def test_correct_password_signs_in_and_redirects(self):
        r = self.post(self.user.email, PASSWORD)
        self.assertRedirects(r, reverse("controls:list"), fetch_redirect_response=False)
        self.assertTrue(self.signed_in())

    def test_wrong_password_shows_generic_error(self):
        r = self.post(self.user.email, "wrong-password-xyz")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, GENERIC_LOGIN_ERROR)
        self.assertFalse(self.signed_in())

    def test_unknown_email_gets_the_same_message(self):
        r = self.post("nobody@kestrel.example", PASSWORD)
        self.assertContains(r, GENERIC_LOGIN_ERROR)
        self.assertFalse(self.signed_in())

    def test_invalid_input_is_rejected(self):
        r = self.post("not-an-email", "")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.signed_in())

    def test_five_failures_lock_the_account(self):
        for _ in range(5):
            self.post(self.user.email, "wrong-password-xyz")
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.locked_until)

    def test_correct_password_is_refused_while_locked(self):
        for _ in range(5):
            self.post(self.user.email, "wrong-password-xyz")
        r = self.post(self.user.email, PASSWORD)
        self.assertContains(r, GENERIC_LOGIN_ERROR)
        self.assertFalse(self.signed_in())

    def test_lock_expires_after_fifteen_minutes(self):
        User.objects.filter(pk=self.user.pk).update(
            locked_until=timezone.now() - timedelta(minutes=1)
        )
        r = self.post(self.user.email, PASSWORD)
        self.assertRedirects(r, reverse("controls:list"), fetch_redirect_response=False)

    def test_four_failures_do_not_lock(self):
        for _ in range(4):
            self.post(self.user.email, "wrong-password-xyz")
        self.user.refresh_from_db()
        self.assertIsNone(self.user.locked_until)

    def test_failures_outside_fifteen_minutes_do_not_add_up(self):
        for _ in range(4):
            self.post(self.user.email, "wrong-password-xyz")
        User.objects.filter(pk=self.user.pk).update(
            first_failed_at=timezone.now() - timedelta(minutes=16)
        )
        self.post(self.user.email, "wrong-password-xyz")
        self.user.refresh_from_db()
        self.assertIsNone(self.user.locked_until)

    def test_deactivated_user_cannot_sign_in_and_row_is_kept(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        r = self.post(self.user.email, PASSWORD)
        self.assertContains(r, GENERIC_LOGIN_ERROR)
        self.assertFalse(self.signed_in())
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class LogoutAndProtectionTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.user = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        r = self.client.get(reverse("accounts:logout"))
        self.assertEqual(r.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

    def test_post_logout_ends_the_session(self):
        self.client.force_login(self.user)
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_not_signed_in_is_redirected_to_login(self):
        r = self.client.get(reverse("controls:list"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])
