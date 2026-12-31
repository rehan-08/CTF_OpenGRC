from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import user_services as services
from core.models import AuditEvent, User
from core.services.errors import Conflict
from core.tests.helpers import FAST_HASHERS, PASSWORD, make_org, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AccountManagementTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.kestrel, "dana@kestrel.example", User.Role.ADMIN)
        self.second_admin = make_user(self.kestrel, "marcus@kestrel.example", User.Role.ADMIN)
        self.viewer = make_user(self.kestrel, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)

    def sign_in(self, email):
        return self.client.post(reverse("accounts:login"), {"email": email, "password": PASSWORD})

    def test_admin_deactivates_a_user_and_it_is_audited(self):
        services.update_user_active(self.admin, self.owner.pk, active=False)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.is_active)
        self.assertTrue(AuditEvent.objects.filter(action="user.deactivated",
                                                  target_id=str(self.owner.pk)).exists())

    def test_a_deactivated_user_cannot_sign_in(self):
        services.update_user_active(self.admin, self.owner.pk, active=False)
        self.assertNotEqual(self.sign_in(self.owner.email).status_code, 302)

    def test_deactivation_ends_the_users_open_sessions(self):
        target = Client()
        target.force_login(self.owner)
        self.assertEqual(target.get(reverse("controls:list")).status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(
            self.client.post(reverse("manage:user_deactivate", args=[self.owner.pk])).status_code, 302)
        self.assertEqual(target.get(reverse("controls:list")).status_code, 302)

    def test_admin_cannot_deactivate_their_own_account(self):
        with self.assertRaises(Conflict):
            services.update_user_active(self.admin, self.admin.pk, active=False)

    def test_last_active_admin_cannot_be_demoted(self):
        services.update_user_role(self.admin, self.second_admin.pk, role=User.Role.AUDITOR)
        with self.assertRaises(Conflict):
            services.update_user_role(self.admin, self.admin.pk, role=User.Role.AUDITOR)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.Role.ADMIN)

    def test_role_change_is_audited(self):
        services.update_user_role(self.admin, self.viewer.pk, role=User.Role.AUDITOR)
        self.viewer.refresh_from_db()
        self.assertEqual(self.viewer.role, User.Role.AUDITOR)
        self.assertTrue(AuditEvent.objects.filter(action="user.role_changed").exists())

    def test_reactivation_clears_the_lockout_and_sign_in_works(self):
        self.owner.is_active = False
        self.owner.failed_login_count = 5
        self.owner.first_failed_at = timezone.now()
        self.owner.locked_until = timezone.now() + timedelta(minutes=15)
        self.owner.save()
        services.update_user_active(self.admin, self.owner.pk, active=True)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.failed_login_count, 0)
        self.assertIsNone(self.owner.locked_until)
        self.assertEqual(self.sign_in(self.owner.email).status_code, 302)

    def test_reactivating_an_active_user_is_a_conflict(self):
        with self.assertRaises(Conflict):
            services.update_user_active(self.admin, self.owner.pk, active=True)

    def test_another_organizations_admin_gets_404(self):
        with self.assertRaises(Http404):
            services.update_user_active(self.blue_admin, self.owner.pk, active=False)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)

    def test_business_user_cannot_manage_accounts(self):
        with self.assertRaises(PermissionDenied):
            services.update_user_active(self.owner, self.viewer.pk, active=False)

    def test_viewer_gets_403_on_the_user_page(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("manage:user_list")).status_code, 403)

    def test_anonymous_user_is_sent_to_sign_in(self):
        r = self.client.get(reverse("manage:user_list"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])

    def test_deactivate_needs_post(self):
        self.client.force_login(self.admin)
        self.assertEqual(
            self.client.get(reverse("manage:user_deactivate", args=[self.owner.pk])).status_code, 405)

    def test_admin_deactivates_through_the_page(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("manage:user_deactivate", args=[self.owner.pk]))
        self.assertEqual(r.status_code, 302)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.is_active)

    def test_user_page_lists_only_the_admins_organization(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("manage:user_list"))
        self.assertContains(r, "lucy@kestrel.example")
        self.assertNotContains(r, "admin@blue.example")
