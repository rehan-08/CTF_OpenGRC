from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Invite, User
from core.tests.helpers import FAST_HASHERS, make_org, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class DuplicateInviteTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.client.force_login(self.admin)
        self.url = reverse("accounts:invite_create")

    @patch("accounts.views.async_task")
    def test_second_pending_invite_for_the_same_email_is_refused(self, task):
        data = {"email": "new@kestrel.example", "role": "auditor"}
        first = self.client.post(self.url, data)
        second = self.client.post(self.url, data)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertContains(second, "already pending")
        self.assertEqual(Invite.objects.filter(email="new@kestrel.example").count(), 1)
        self.assertEqual(task.call_count, 1)
