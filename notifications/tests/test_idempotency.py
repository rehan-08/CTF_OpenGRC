from datetime import date, timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from audit.models import Action
from core.models import User
from core.tests.helpers import FAST_HASHERS, make_action, make_issue, make_org, make_user
from notifications.models import ReminderLog
from notifications.services import assign_action
from notifications.tasks import send_action_reminders, send_owner_reminder

TODAY = date(2026, 12, 18)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class ReminderIdempotencyTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        make_action(organization=self.org, owner=self.owner,
                    title="Confirm bank change", due_date=TODAY + timedelta(days=3))

    def test_second_send_on_the_same_day_sends_nothing(self):
        self.assertTrue(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertFalse(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(ReminderLog.objects.filter(owner=self.owner, sent_on=TODAY).count(), 1)

    def test_second_daily_run_queues_nothing_for_an_owner_already_sent(self):
        with patch("notifications.tasks.async_task"):
            self.assertEqual(send_action_reminders(today=TODAY), 1)
        send_owner_reminder(self.owner.pk, TODAY.isoformat())
        with patch("notifications.tasks.async_task") as task:
            self.assertEqual(send_action_reminders(today=TODAY), 0)
        task.assert_not_called()

    def test_failed_send_leaves_no_claim_so_a_retry_sends_once(self):
        with patch("notifications.tasks.send_reminder_email", side_effect=OSError("relay down")):
            with self.assertRaises(OSError):
                send_owner_reminder(self.owner.pk, TODAY.isoformat())
        self.assertFalse(ReminderLog.objects.exists())
        self.assertTrue(send_owner_reminder(self.owner.pk, TODAY.isoformat()))
        self.assertEqual(len(mail.outbox), 1)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AssignmentIdempotencyTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.issue = make_issue(self.org)

    def test_assigning_the_same_action_twice_creates_one_action_and_one_email(self):
        due = TODAY + timedelta(days=5)
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                first = assign_action(organization=self.org, owner=self.owner,
                                      title="Send vendor form", due_date=due, issue=self.issue)
                second = assign_action(organization=self.org, owner=self.owner,
                                       title="Send vendor form", due_date=due, issue=self.issue)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Action.objects.filter(title="Send vendor form").count(), 1)
        self.assertEqual(task.call_count, 1)
