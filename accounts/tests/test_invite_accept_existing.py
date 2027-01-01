from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.services import create_invite, hash_token
from core.models import Invite, User
from core.tests.helpers import FAST_HASHERS, make_org, make_user

PASSWORD = "a-strong-passphrase-2026"
FORM = {"first_name": "New", "last_name": "Person",
        "password": PASSWORD, "password_confirm": PASSWORD}


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AcceptInviteWhenAccountExistsTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)

    def invite(self, email="new@kestrel.example", role="auditor"):
        raw = create_invite(organization=self.org, email=email, role=role, created_by=self.admin)
        return raw, reverse("accounts:invite_accept", args=[raw])

    def test_invite_for_an_existing_account_gets_a_clear_message_and_is_not_used(self):
        raw, url = self.invite()                       # invite sent first ...
        make_user(self.org, "new@kestrel.example", User.Role.VIEWER)   # ... then an account exists
        r = self.client.post(url, FORM)
        self.assertEqual(r.status_code, 409)           # not a server error
        self.assertContains(r, "already exists", status_code=409)
        self.assertEqual(User.objects.filter(email="new@kestrel.example").count(), 1)
        self.assertIsNone(Invite.all_objects.get(token_hash=hash_token(raw)).accepted_at)

    def test_link_for_an_existing_account_shows_the_message_not_the_form(self):
        _, url = self.invite()
        make_user(self.org, "new@kestrel.example", User.Role.VIEWER)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 409)
        self.assertNotContains(r, 'name="password"', status_code=409)

    def test_second_invite_for_the_same_email_is_refused_after_the_first_is_accepted(self):
        _, first = self.invite()
        _, second = self.invite()
        self.assertEqual(self.client.post(first, FORM).status_code, 302)
        r = self.client.post(second, FORM)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(User.objects.filter(email="new@kestrel.example").count(), 1)

    def test_a_normal_invite_still_creates_the_account(self):
        _, url = self.invite()
        self.assertEqual(self.client.post(url, FORM).status_code, 302)
        self.assertTrue(User.objects.filter(email="new@kestrel.example", role="auditor").exists())
