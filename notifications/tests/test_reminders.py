from datetime import date, timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from audit.models import Action
from core.models import User
from core.tests.helpers import FAST_HASHERS, make_action, make_org, make_user
from notifications.tasks import send_action_reminders, send_owner_reminder

TODAY = date(2026, 12, 18)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ReminderTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)

    def action(self, days, title="Confirm bank change", owner=None, status=Action.Status.OPEN):
        return make_action(
            organization=self.org,
            owner=owner or self.owner,
            title=title,
            due_date=TODAY + timedelta(days=days),
            status=status,
        )

    def test_action_due_within_seven_days_is_emailed(self):
        self.action(3)
        self.assertTrue(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["lucy@kestrel.example"])
        self.assertIn("Confirm bank change", mail.outbox[0].body)

    def test_action_due_exactly_in_seven_days_is_emailed(self):
        self.action(7)
        send_owner_reminder(self.owner.pk, TODAY.isoformat())
        self.assertEqual(len(mail.outbox), 1)

    def test_overdue_action_is_listed_as_overdue(self):
        self.action(-2, title="Late follow-up")
        send_owner_reminder(self.owner.pk, TODAY.isoformat())
        self.assertIn("Overdue", mail.outbox[0].body)
        self.assertIn("Late follow-up", mail.outbox[0].body)

    def test_action_due_later_than_seven_days_is_not_queued(self):
        self.action(8)
        with patch("notifications.tasks.async_task") as task:
            self.assertEqual(send_action_reminders(today=TODAY), 0)
        task.assert_not_called()

    def test_done_actions_are_not_emailed(self):
        self.action(1, status=Action.Status.CLOSED)
        self.assertFalse(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertEqual(len(mail.outbox), 0)

    def test_deactivated_owner_is_not_emailed(self):
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.action(1)
        self.assertFalse(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertEqual(len(mail.outbox), 0)

    def test_one_email_per_owner_lists_all_their_actions(self):
        self.action(1, title="First item")
        self.action(-1, title="Second item")
        send_owner_reminder(self.owner.pk, TODAY.isoformat())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("First item", mail.outbox[0].body)
        self.assertIn("Second item", mail.outbox[0].body)

    def test_daily_job_queues_one_task_per_owner(self):
        other = make_user(self.org, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.action(1)
        self.action(2, owner=other)
        with patch("notifications.tasks.async_task") as task:
            self.assertEqual(send_action_reminders(today=TODAY), 2)
        self.assertEqual(task.call_count, 2)
        queued_owners = {c.args[1] for c in task.call_args_list}
        self.assertEqual(queued_owners, {self.owner.pk, other.pk})
        for c in task.call_args_list:
            self.assertEqual(c.args[0], "notifications.tasks.send_owner_reminder")

    def test_a_failed_send_does_not_block_other_owners(self):
        other = make_user(self.org, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.action(1)
        self.action(2, owner=other)
        with patch("notifications.tasks.send_reminder_email", side_effect=[OSError("relay down"), None]):
            with self.assertRaises(OSError):
                send_owner_reminder(self.owner.pk, TODAY.isoformat())
            # The second owner's task is independent and still sends.
            self.assertTrue(send_owner_reminder(other.pk, TODAY.isoformat()))
