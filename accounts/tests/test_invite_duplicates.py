from urllib.parse import urlparse

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Invite, User
from core.tests.helpers import FAST_HASHERS, make_org, make_user


def path_of(link):
    return urlparse(link).path


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ReplacingInviteTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.client.force_login(self.admin)
        self.url = reverse("accounts:invite_create")

    def test_a_newer_invite_replaces_the_pending_one(self):
        data = {"email": "new@kestrel.example", "role": "auditor"}
        first = self.client.post(self.url, data).context["link"]
        second = self.client.post(self.url, data).context["link"]
        self.assertEqual(self.client.get(path_of(first)).status_code, 400)
        self.assertEqual(self.client.get(path_of(second)).status_code, 200)
        pending = Invite.objects.filter(
            email="new@kestrel.example", accepted_at__isnull=True, expires_at__gt=timezone.now()
        )
        self.assertEqual(pending.count(), 1)
