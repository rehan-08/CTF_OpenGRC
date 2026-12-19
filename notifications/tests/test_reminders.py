from datetime import date, timedelta

from django.core import mail
from django.test import TestCase, override_settings

from core.models import Action, User
from core.tests.helpers import FAST_HASHERS, make_org, make_user
from notifications.tasks import send_action_reminders

TODAY = date(2026, 12, 18)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ReminderTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)

    def action(self, days, title="Confirm bank change", owner=None, status=Action.Status.OPEN):
        return Action.objects.create(
            organization=self.org,
            owner=owner or self.owner,
            title=title,
            due_date=TODAY + timedelta(days=days),
            status=status,
        )

    def test_action_due_within_seven_days_is_emailed(self):
        self.action(3)
        self.assertEqual(send_action_reminders(today=TODAY), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["lucy@kestrel.example"])
        self.assertIn("Confirm bank change", mail.outbox[0].body)

    def test_action_due_exactly_in_seven_days_is_emailed(self):
        self.action(7)
        send_action_reminders(today=TODAY)
        self.assertEqual(len(mail.outbox), 1)

    def test_overdue_action_is_emailed_as_overdue(self):
        self.action(-2, title="Late follow-up")
        send_action_reminders(today=TODAY)
        self.assertIn("Overdue", mail.outbox[0].body)
        self.assertIn("Late follow-up", mail.outbox[0].body)

    def test_action_due_later_than_seven_days_is_not_emailed(self):
        self.action(8)
        self.assertEqual(send_action_reminders(today=TODAY), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_done_actions_are_not_emailed(self):
        self.action(1, status=Action.Status.DONE)
        send_action_reminders(today=TODAY)
        self.assertEqual(len(mail.outbox), 0)

    def test_deactivated_owner_is_not_emailed(self):
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.action(1)
        send_action_reminders(today=TODAY)
        self.assertEqual(len(mail.outbox), 0)

    def test_one_email_per_owner_lists_all_their_actions(self):
        self.action(1, title="First item")
        self.action(-1, title="Second item")
        send_action_reminders(today=TODAY)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("First item", mail.outbox[0].body)
        self.assertIn("Second item", mail.outbox[0].body)
