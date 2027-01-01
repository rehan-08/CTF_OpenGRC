"""Role, sign-in and organization rules per view.

Public views (login, invite accept) have no role or sign-in rule, so their
"not signed in" and "wrong role" cases are checked as "works without sign-in".
"""
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.services import create_invite
from core.models import Invite, User
from core.tests.helpers import FAST_HASHERS, make_control, make_org, make_user, join_project, make_project

NEW_PASSWORD = "a-strong-passphrase-2026"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ViewRuleMatrixTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.kestrel_admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other_owner = make_user(self.kestrel, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.own_control = make_control(self.kestrel, "P2P-02", owner=self.owner)
        self.other_control = make_control(self.kestrel, "P2P-04", owner=self.other_owner)
        self.blue_control = make_control(self.blue, "BH-AP-01")
        project = make_project(self.kestrel)
        join_project(make_user(self.kestrel, "auditor-member@kestrel.example", User.Role.AUDITOR), project)
        self.project = project

    def role_user(self, role):
        user = make_user(self.kestrel, f"{role.value}@kestrel.example", role)
        if role in (User.Role.PROJECT_MANAGER, User.Role.AUDITOR, User.Role.VIEWER):
            project_role = {"project_manager": "MANAGER", "auditor": "AUDITOR",
                            "viewer": "VIEWER"}[role.value]
            join_project(user, self.project, role=project_role)
        return user

    # Not signed in

    def test_protected_views_redirect_anonymous_users_to_login(self):
        for url in [
            reverse("accounts:invite_create"),
            reverse("controls:list"),
            reverse("controls:detail", args=[self.own_control.pk]),
        ]:
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse("accounts:login"), r["Location"])

    def test_logout_anonymous_post_redirects_to_login(self):
        r = self.client.post(reverse("accounts:logout"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])

    def test_public_views_work_without_sign_in(self):
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)
        raw = create_invite(
            organization=self.kestrel, email="new@kestrel.example",
            role="viewer", created_by=self.kestrel_admin,
        )
        self.assertEqual(
            self.client.get(reverse("accounts:invite_accept", args=[raw])).status_code, 200
        )

    def test_signed_in_user_visiting_login_is_redirected(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 302)

    # Wrong role

    def test_invite_create_is_admin_only(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                user = self.role_user(role)
                self.client.force_login(user)
                r = self.client.post(
                    reverse("accounts:invite_create"),
                    {"email": f"invitee.{role.value}@kestrel.example", "role": "viewer"},
                )
                expected = 200 if role == User.Role.ADMIN else 403
                self.assertEqual(r.status_code, expected)
                self.client.logout()
        self.assertEqual(Invite.objects.count(), 1)  # only the admin's invite was created

    def test_every_role_can_sign_out_with_post(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                self.client.force_login(self.role_user(role))
                self.client.post(reverse("accounts:logout"))
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_control_list_visibility_by_role(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                self.client.force_login(self.role_user(role))
                r = self.client.get(reverse("controls:list"))
                self.assertEqual(r.status_code, 200)
                if role == User.Role.BUSINESS_USER:
                    self.assertNotContains(r, "P2P-04")
                else:
                    self.assertContains(r, "P2P-04")
                self.client.logout()

    def test_control_detail_by_role_for_another_owners_control(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                self.client.force_login(self.role_user(role))
                r = self.client.get(reverse("controls:detail", args=[self.other_control.pk]))
                expected = 404 if role == User.Role.BUSINESS_USER else 200
                self.assertEqual(r.status_code, expected)
                self.client.logout()

    def test_owner_can_open_own_control(self):
        self.client.force_login(self.owner)
        r = self.client.get(reverse("controls:detail", args=[self.own_control.pk]))
        self.assertEqual(r.status_code, 200)

    # Other organization

    def test_other_organization_control_is_not_found_for_every_role(self):
        for role in User.Role:
            with self.subTest(role=role.value):
                self.client.force_login(self.role_user(role))
                r = self.client.get(reverse("controls:detail", args=[self.blue_control.pk]))
                self.assertEqual(r.status_code, 404)
                self.client.logout()

    def test_invite_from_another_organization_creates_user_there(self):
        raw = create_invite(
            organization=self.blue, email="new.blue@blue.example",
            role="viewer", created_by=self.blue_admin,
        )
        r = self.client.post(reverse("accounts:invite_accept", args=[raw]), {
            "first_name": "New", "last_name": "Blue",
            "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD,
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(email="new.blue@blue.example").organization, self.blue)
        self.assertFalse(User.objects.filter(email="new.blue@blue.example", organization=self.kestrel).exists())

    # Invalid input

    def test_invalid_control_id_is_not_found(self):
        self.client.force_login(self.kestrel_admin)
        self.assertEqual(self.client.get("/controls/not-a-uuid/").status_code, 404)

    def test_invalid_invite_token_is_refused(self):
        self.assertEqual(
            self.client.get(reverse("accounts:invite_accept", args=["not-a-real-token"])).status_code,
            400,
        )
