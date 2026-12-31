from datetime import date
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase, override_settings

from audit import services
from audit.models import Action, Issue
from core.models import User
from core.services.errors import Conflict, InvalidInput
from core.tests.helpers import FAST_HASHERS, make_action, make_org, make_project, make_user

DUE = date(2027, 1, 31)
TEXTS = dict(condition="Bank details changed", criteria="Changes need a callback",
             cause="No callback rule", effect="Payment fraud risk",
             recommendation="Add a callback check")


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class WorkflowTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.admin = make_user(self.org, "dana@kestrel.example", User.Role.ADMIN)
        self.pm = make_user(self.org, "marcus@kestrel.example", User.Role.PROJECT_MANAGER)
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other = make_user(self.org, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.project = make_project(self.org)

    def issue(self, **changes):
        data = dict(project=self.project, title="Callback missing", severity="High",
                    owner=self.owner, **TEXTS)
        data.update(changes)
        return services.create_issue(self.auditor, **data)

    def published(self, **changes):
        issue = self.issue(**changes)
        services.publish_issue(self.pm, issue.pk, expected_version=str(issue.version))
        issue.refresh_from_db()
        return issue

    def action(self, issue, owner=None, status="OPEN"):
        return make_action(organization=self.org, owner=owner or self.owner, title="Send form",
                           due_date=DUE, issue=issue, status=status)

    # Issues

    def test_a_new_issue_is_a_draft(self):
        self.assertEqual(self.issue().status, Issue.Status.DRAFT)

    def test_publish_names_what_is_missing(self):
        issue = self.issue(condition="", recommendation="")
        with self.assertRaises(InvalidInput) as caught:
            services.publish_issue(self.pm, issue.pk, expected_version=str(issue.version))
        self.assertIn("condition", str(caught.exception))
        self.assertIn("recommendation", str(caught.exception))

    def test_publish_opens_the_issue_records_who_and_emails_the_owner(self):
        issue = self.issue()
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                services.publish_issue(self.pm, issue.pk, expected_version=str(issue.version))
        issue.refresh_from_db()
        self.assertEqual(issue.status, Issue.Status.OPEN)
        self.assertEqual(issue.published_by, self.pm)
        task.assert_called_once()
        self.assertEqual(task.call_args.args[1], "lucy@kestrel.example")

    def test_only_admin_and_project_manager_publish(self):
        issue = self.issue()
        for user in (self.auditor, self.viewer):
            with self.subTest(user=user.email), self.assertRaises(PermissionDenied):
                services.publish_issue(user, issue.pk, expected_version=str(issue.version))

    def test_publishing_twice_is_a_conflict(self):
        issue = self.published()
        with self.assertRaises(Conflict):
            services.publish_issue(self.pm, issue.pk, expected_version=str(issue.version))

    def test_stale_publish_is_a_conflict(self):
        with self.assertRaises(Conflict):
            services.publish_issue(self.pm, self.issue().pk, expected_version="999")

    def test_an_issue_cannot_close_while_an_action_is_open(self):
        issue = self.published()
        self.action(issue)
        with self.assertRaises(Conflict):
            services.close_issue(self.pm, issue.pk, expected_version=str(issue.version))

    def test_an_issue_closes_when_all_its_actions_are_closed(self):
        issue = self.published()
        self.action(issue, status="CLOSED")
        services.close_issue(self.pm, issue.pk, expected_version=str(issue.version))
        issue.refresh_from_db()
        self.assertEqual(issue.status, Issue.Status.CLOSED)

    def test_a_viewer_cannot_close_an_issue(self):
        issue = self.published()
        with self.assertRaises(PermissionDenied):
            services.close_issue(self.viewer, issue.pk, expected_version=str(issue.version))

    # Actions

    def test_the_owner_submits_with_a_note(self):
        action = self.action(self.published())
        services.submit_action(self.owner, action.pk, expected_version=str(action.version),
                               note="Form sent to the vendor")
        action.refresh_from_db()
        self.assertEqual(action.status, Action.Status.SUBMITTED)
        self.assertEqual(action.submission_note, "Form sent to the vendor")

    def test_a_submission_needs_a_note(self):
        action = self.action(self.published())
        with self.assertRaises(InvalidInput):
            services.submit_action(self.owner, action.pk,
                                   expected_version=str(action.version), note="   ")

    def test_another_business_user_cannot_see_the_action_to_submit_it(self):
        action = self.action(self.published())
        with self.assertRaises(Http404):
            services.submit_action(self.other, action.pk,
                                   expected_version=str(action.version), note="x")

    def test_an_auditor_cannot_submit(self):
        action = self.action(self.published())
        with self.assertRaises(PermissionDenied):
            services.submit_action(self.auditor, action.pk,
                                   expected_version=str(action.version), note="x")

    def test_an_action_on_a_draft_issue_cannot_be_submitted(self):
        action = self.action(self.issue())
        with self.assertRaises(Conflict):
            services.submit_action(self.owner, action.pk,
                                   expected_version=str(action.version), note="x")

    def test_only_a_submitted_action_can_be_closed(self):
        action = self.action(self.published())
        with self.assertRaises(Conflict):
            services.close_action(self.pm, action.pk, expected_version=str(action.version))

    def test_a_submitted_action_closes_and_records_who_closed_it(self):
        action = self.action(self.published())
        services.submit_action(self.owner, action.pk, expected_version=str(action.version), note="Sent")
        action.refresh_from_db()
        services.close_action(self.pm, action.pk, expected_version=str(action.version))
        action.refresh_from_db()
        self.assertEqual(action.status, Action.Status.CLOSED)
        self.assertEqual(action.closed_by, self.pm)

    def test_a_rejection_needs_a_reason_and_returns_the_action_to_open(self):
        action = self.action(self.published())
        services.submit_action(self.owner, action.pk, expected_version=str(action.version), note="Sent")
        action.refresh_from_db()
        with self.assertRaises(InvalidInput):
            services.reject_action(self.pm, action.pk, expected_version=str(action.version), comment="")
        services.reject_action(self.pm, action.pk, expected_version=str(action.version),
                               comment="Attach the callback log")
        action.refresh_from_db()
        self.assertEqual(action.status, Action.Status.OPEN)
        self.assertEqual(action.auditor_comment, "Attach the callback log")

    # Due dates, overdue, my actions

    def test_a_due_date_change_on_a_published_issue_needs_a_reason(self):
        action = self.action(self.published())
        with self.assertRaises(InvalidInput):
            services.update_action(self.pm, action.pk, expected_version=str(action.version),
                                   due_date=date(2027, 3, 1))
        services.update_action(self.pm, action.pk, expected_version=str(action.version),
                               due_date=date(2027, 3, 1), reason="The vendor was on leave")
        action.refresh_from_db()
        self.assertEqual(action.due_date, date(2027, 3, 1))

    def test_a_due_date_change_on_a_draft_issue_needs_no_reason(self):
        action = self.action(self.issue())
        services.update_action(self.pm, action.pk, expected_version=str(action.version),
                               due_date=date(2027, 3, 1))

    def test_overdue_means_past_due_and_not_closed(self):
        late = make_action(organization=self.org, owner=self.owner, title="Late",
                           due_date=date(2020, 1, 1), issue=self.published())
        self.assertTrue(late.is_overdue)
        late.status = Action.Status.CLOSED
        self.assertFalse(late.is_overdue)

    def test_my_actions_shows_published_work_and_hides_drafts(self):
        self.action(self.published())
        self.action(self.issue())
        self.assertEqual(services.my_actions(self.owner).count(), 1)
