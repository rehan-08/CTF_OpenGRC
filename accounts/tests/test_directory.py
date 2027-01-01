from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import User
from core.tests.helpers import FAST_HASHERS, make_org, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class DirectoryTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)

    def test_admin_and_auditor_see_the_list(self):
        for user in (self.admin, self.auditor):
            self.client.force_login(user)
            r = self.client.get(reverse("directory_users"))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "lucy@kestrel.example")

    def test_the_list_never_shows_another_organization(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse("directory_users")), "admin@blue.example")

    def test_viewer_and_business_user_get_403(self):
        for user in (self.viewer, self.owner):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("directory_users")).status_code, 403)

    def test_anonymous_is_sent_to_sign_in(self):
        r = self.client.get(reverse("directory_users"))
        self.assertEqual(r.status_code, 302)

    def test_auditor_sees_limited_fields_on_a_user(self):
        self.client.force_login(self.auditor)
        r = self.client.get(reverse("directory_user", args=[self.owner.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "lucy@kestrel.example")

    def test_admin_sees_full_fields_on_a_user(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("directory_user", args=[self.owner.pk]))
        self.assertContains(r, "lucy@kestrel.example")

    def test_another_organizations_user_is_404(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("directory_user", args=[self.blue_admin.pk]))
        self.assertEqual(r.status_code, 404)
