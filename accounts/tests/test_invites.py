from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.services import create_invite, hash_token
from core.models import Invite, User
from core.tests.helpers import FAST_HASHERS, make_org, make_user, run_queued

NEW_PASSWORD = "a-strong-passphrase-2026"


@patch("notifications.invite_mail.async_task", new=run_queued)
@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class InviteCreateTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.url = reverse("accounts:invite_create")

    def test_admin_creates_invite_shows_link_and_emails_it_in_this_request(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.url, {"email": "new@kestrel.example", "role": "auditor"})
        self.assertEqual(r.status_code, 200)
        link = r.context["link"]
        token = link.rstrip("/").split("/")[-1]
        invite = Invite.objects.get(email="new@kestrel.example")
        self.assertEqual(invite.token_hash, hash_token(token))
        self.assertNotEqual(invite.token_hash, token)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["new@kestrel.example"])
        self.assertIn(link, mail.outbox[0].body)

    def test_email_failure_still_shows_the_link_and_keeps_the_invite(self):
        self.client.force_login(self.admin)
        with patch("accounts.views.queue_invite_email", side_effect=OSError("relay down")):
            r = self.client.post(self.url, {"email": "new@kestrel.example", "role": "auditor"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "could not be sent")
        self.assertIn("/invites/", r.context["link"])
        self.assertTrue(Invite.objects.filter(email="new@kestrel.example").exists())

    def test_invalid_email_creates_nothing(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.url, {"email": "not-an-email", "role": "auditor"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Invite.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_existing_account_email_is_refused(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.url, {"email": "dana@kestrel.example", "role": "viewer"})
        self.assertContains(r, "already exists")
        self.assertFalse(Invite.objects.exists())

    def test_not_signed_in_is_redirected(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])

    def test_each_role_except_admin_gets_forbidden(self):
        for role in User.Role:
            if role == User.Role.ADMIN:
                continue
            with self.subTest(role=role.value):
                user = make_user(self.org, f"{role.value}@kestrel.example", role)
                self.client.force_login(user)
                r = self.client.post(self.url, {"email": f"x.{role.value}@kestrel.example", "role": "viewer"})
                self.assertEqual(r.status_code, 403)
                self.client.logout()
        self.assertFalse(Invite.objects.exists())


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class InviteAcceptTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)

    def new_invite(self, email="new@kestrel.example", role="auditor"):
        raw = create_invite(organization=self.org, email=email, role=role, created_by=self.admin)
        return raw, reverse("accounts:invite_accept", args=[raw])

    def test_valid_link_creates_account_in_inviting_org_with_role(self):
        raw, url = self.new_invite()
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(url, {
            "first_name": "New", "last_name": "Auditor",
            "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD,
        })
        self.assertRedirects(r, reverse("accounts:login"), fetch_redirect_response=False)
        user = User.objects.get(email="new@kestrel.example")
        self.assertEqual(user.organization, self.org)
        self.assertEqual(user.role, User.Role.AUDITOR)
        self.assertTrue(user.check_password(NEW_PASSWORD))
        self.assertIsNotNone(Invite.all_objects.get(token_hash=hash_token(raw)).accepted_at)

    def test_link_is_single_use(self):
        _, url = self.new_invite()
        data = {"first_name": "A", "last_name": "B",
                "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD}
        self.client.post(url, data)
        r = self.client.post(url, {**data, "email": "other@kestrel.example"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(User.objects.filter(email="new@kestrel.example").count(), 1)

    def test_expired_link_is_refused(self):
        raw, url = self.new_invite()
        Invite.all_objects.filter(token_hash=hash_token(raw)).update(
            expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(url).status_code, 400)

    def test_unknown_token_is_refused(self):
        r = self.client.get(reverse("accounts:invite_accept", args=["not-a-real-token"]))
        self.assertEqual(r.status_code, 400)

    def test_mismatched_passwords_create_nothing(self):
        _, url = self.new_invite()
        r = self.client.post(url, {
            "first_name": "A", "last_name": "B",
            "password": NEW_PASSWORD, "password_confirm": "different-passphrase-99",
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email="new@kestrel.example").exists())

    def test_weak_password_creates_nothing(self):
        _, url = self.new_invite()
        r = self.client.post(url, {
            "first_name": "A", "last_name": "B", "password": "short", "password_confirm": "short",
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email="new@kestrel.example").exists())
