from datetime import date
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from audit.models import Action
from core.models import User
from core.tests.helpers import FAST_HASHERS, make_issue, make_org, make_user
from notifications.emails import send_assignment_email
from notifications.services import assign_action


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class AssignActionTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.owner = make_user(self.kestrel, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_user = make_user(self.blue, "bh@blue.example", User.Role.BUSINESS_USER)
        self.issue = make_issue(self.kestrel)
        self.blue_issue = make_issue(self.blue)

    @patch("notifications.services.async_task")
    def test_assignment_creates_action_under_the_issue_and_queues_email(self, task):
        with self.captureOnCommitCallbacks(execute=True):
            action = assign_action(
                organization=self.kestrel, owner=self.owner, title="Confirm bank change",
                due_date=date(2026, 12, 25), issue=self.issue,
            )
        self.assertEqual(action.issue, self.issue)
        self.assertEqual(Action.objects.get(pk=action.pk).owner, self.owner)
        task.assert_called_once()
        self.assertEqual(task.call_args.args[0], "notifications.emails.send_assignment_email")

    @patch("notifications.services.async_task")
    def test_email_is_queued_only_after_the_row_commits(self, task):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            assign_action(organization=self.kestrel, owner=self.owner, title="Wait for commit",
                          due_date=date(2026, 12, 25), issue=self.issue)
        task.assert_not_called()
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        task.assert_called_once()

    @patch("notifications.services.async_task")
    def test_owner_from_another_organization_is_refused(self, task):
        with self.assertRaises(ValueError):
            assign_action(organization=self.kestrel, owner=self.blue_user,
                          title="Cross-org", due_date=date(2026, 12, 25), issue=self.issue)
        self.assertFalse(Action.objects.exists())
        task.assert_not_called()

    @patch("notifications.services.async_task")
    def test_issue_from_another_organization_is_refused(self, task):
        with self.assertRaises(ValueError):
            assign_action(organization=self.kestrel, owner=self.owner,
                          title="Cross-org issue", due_date=date(2026, 12, 25), issue=self.blue_issue)
        self.assertFalse(Action.objects.exists())
        task.assert_not_called()

    def test_assignment_email_is_sent_to_the_owner(self):
        send_assignment_email("lucy@kestrel.example", "Lucy Brennan",
                              "Confirm bank change", "2026-12-25", "Kestrel Supply Co.")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Confirm bank change", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["lucy@kestrel.example"])
