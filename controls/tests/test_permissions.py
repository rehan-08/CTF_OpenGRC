from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user, join_project, make_project


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ControlAccessTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.lucy = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.raj = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.priya = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.p2p02 = make_control(self.kestrel, "P2P-02", owner=self.lucy)
        self.p2p04 = make_control(self.kestrel, "P2P-04", owner=self.raj)
        self.blue_control = make_control(self.blue, "BH-AP-01")
        self.list_url = reverse("controls:list")
        join_project(self.priya, make_project(self.kestrel))

    def test_not_signed_in_is_redirected_on_list_and_detail(self):
        for url in [self.list_url, reverse("controls:detail", args=[self.p2p02.pk])]:
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse("accounts:login"), r["Location"])

    def test_every_role_can_open_the_control_list(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                user = make_user(self.kestrel, f"{role.value}@kestrel.example", role)
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.list_url).status_code, 200)
                self.client.logout()

    def test_business_user_sees_only_own_controls(self):
        self.client.force_login(self.lucy)
        r = self.client.get(self.list_url)
        self.assertContains(r, "P2P-02")
        self.assertNotContains(r, "P2P-04")

    def test_auditor_sees_all_controls(self):
        self.client.force_login(self.priya)
        r = self.client.get(self.list_url)
        self.assertContains(r, "P2P-02")
        self.assertContains(r, "P2P-04")

    def test_business_user_gets_not_found_on_another_owners_control(self):
        self.client.force_login(self.lucy)
        r = self.client.get(reverse("controls:detail", args=[self.p2p04.pk]))
        self.assertEqual(r.status_code, 404)

    def test_auditor_can_open_any_control_in_own_org(self):
        self.client.force_login(self.priya)
        r = self.client.get(reverse("controls:detail", args=[self.p2p04.pk]))
        self.assertEqual(r.status_code, 200)

    def test_other_organization_control_is_not_found_for_every_role(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                user = make_user(self.kestrel, f"{role.value}@kestrel.example", role)
                self.client.force_login(user)
                r = self.client.get(reverse("controls:detail", args=[self.blue_control.pk]))
                self.assertEqual(r.status_code, 404)
                self.client.logout()

    def test_invalid_control_id_is_not_found(self):
        self.client.force_login(self.priya)
        self.assertEqual(self.client.get("/controls/not-a-uuid/").status_code, 404)
