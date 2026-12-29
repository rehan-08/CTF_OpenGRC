from django.test import TestCase, override_settings
from django.urls import reverse

from core.audit import record
from core.models import AuditEvent, User
from core.tests.helpers import FAST_HASHERS, PASSWORD, make_control, make_org, make_user


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AuditTrailTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.user = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.control = make_control(self.org, "P2P-02")

    def test_record_stores_organization_actor_target_and_details(self):
        event = record("test.action", actor=self.user, organization=self.org,
                       target=self.control, role="auditor")
        self.assertEqual(event.organization_id, self.org.pk)
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertEqual(event.target_type, "Control")
        self.assertEqual(event.target_id, str(self.control.pk))
        self.assertEqual(event.details, {"role": "auditor"})

    def test_sensitive_and_personal_detail_keys_are_dropped(self):
        event = record("test.action", organization=self.org,
                       password="x", session_token="y", email="a@b.example", reason="ok")
        self.assertEqual(event.details, {"reason": "ok"})

    def test_an_event_cannot_be_changed(self):
        event = record("test.action", organization=self.org)
        event.action = "tampered"
        with self.assertRaises(PermissionError):
            event.save()

    def test_events_cannot_be_deleted_or_bulk_updated(self):
        record("test.action", organization=self.org)
        with self.assertRaises(PermissionError):
            AuditEvent.objects.all().delete()
        with self.assertRaises(PermissionError):
            AuditEvent.objects.all().update(action="x")
        with self.assertRaises(PermissionError):
            AuditEvent.objects.first().delete()
        self.assertEqual(AuditEvent.objects.count(), 1)

    def test_successful_sign_in_is_recorded_without_the_password(self):
        r = self.client.post(reverse("accounts:login"),
                             {"email": self.user.email, "password": PASSWORD})
        self.assertEqual(r.status_code, 302)
        event = AuditEvent.objects.get(action="auth.login.succeeded")
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertNotIn(PASSWORD, str(event.details))

    def test_failed_sign_in_is_recorded_against_the_account(self):
        self.client.post(reverse("accounts:login"),
                         {"email": self.user.email, "password": "wrong-password-xyz"})
        event = AuditEvent.objects.get(action="auth.login.failed")
        self.assertEqual(event.target_id, str(self.user.pk))
        self.assertEqual(event.details, {})
