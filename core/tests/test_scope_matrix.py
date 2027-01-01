from django.test import TestCase, override_settings
from django.urls import reverse

from audit.models import Risk
from core.models import User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user

CONTROL_CODE = "P2P-02MARK"
RISK_CODE = "R-MARK"
LISTS = ["controls:list", "audit:risk_list", "audit:control_test_list", "audit:issue_list"]


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class CrossOrganizationMatrixTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.control = make_control(self.kestrel, CONTROL_CODE, owner=owner)
        self.risk = Risk.objects.create(
            organization=self.kestrel, project=self.control.project, code=RISK_CODE,
            title="Kestrel risk", likelihood="High", impact="High",
        )
        self.blue_users = [
            make_user(self.blue, f"{role.value}@blue.example", role) for role in User.Role
        ]

    def test_every_blue_user_gets_404_on_kestrel_detail_pages(self):
        for user in self.blue_users:
            self.client.force_login(user)
            with self.subTest(role=user.role):
                self.assertEqual(
                    self.client.get(reverse("controls:detail", args=[self.control.pk])).status_code, 404)
                self.assertEqual(
                    self.client.get(reverse("audit:risk_detail", args=[self.risk.pk])).status_code, 404)
            self.client.logout()

    def test_no_blue_user_sees_kestrel_records_in_any_list(self):
        for user in self.blue_users:
            self.client.force_login(user)
            for name in LISTS:
                with self.subTest(role=user.role, url=name):
                    r = self.client.get(reverse(name))
                    self.assertIn(r.status_code, (200, 403))
                    if r.status_code == 200:
                        self.assertNotContains(r, CONTROL_CODE)
                        self.assertNotContains(r, RISK_CODE)
            self.client.logout()
