from datetime import date
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from audit import services
from audit.models import Risk
from core.models import User
from core.tests.helpers import (FAST_HASHERS, make_control, make_issue, make_org, make_project,
                                make_user)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class OwnerChangeEmailTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.other = make_user(self.org, "raj@kestrel.example", User.Role.BUSINESS_USER)
        self.project = make_project(self.org)
        self.issue = make_issue(self.org, project=self.project)

    def make_action(self):
        with patch("notifications.services.async_task"):
            with self.captureOnCommitCallbacks(execute=True):
                return services.create_action(self.auditor, issue=self.issue, owner=self.owner,
                                              title="Send form", due_date=date(2026, 12, 31))

    def test_new_owner_is_emailed_once_after_commit(self):
        action = self.make_action()
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                services.update_action(self.auditor, action.pk,
                                       expected_version=str(action.version), owner=self.other)
        task.assert_called_once()
        self.assertEqual(task.call_args.args[1], "raj@kestrel.example")

    def test_a_title_change_sends_no_email(self):
        action = self.make_action()
        with patch("notifications.services.async_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                services.update_action(self.auditor, action.pk,
                                       expected_version=str(action.version), title="Renamed")
        task.assert_not_called()


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class RecordHistoryPageTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.owner = make_user(self.org, "lucy@kestrel.example", User.Role.BUSINESS_USER)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.org)
        self.risk = Risk.objects.create(organization=self.org, project=self.project, code="R-1",
                                        title="Old title", likelihood="High", impact="High")
        services.update_risk(self.auditor, self.risk.pk, expected_version=str(self.risk.version),
                             title="New title")
        self.url = reverse("audit:record_history", args=["risk", self.risk.pk])

    def test_auditor_sees_the_old_and_new_value(self):
        self.client.force_login(self.auditor)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Old title")
        self.assertContains(r, "New title")

    def test_viewer_can_read_the_history(self):
        viewer = make_user(self.org, "ben@kestrel.example", User.Role.VIEWER)
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_business_user_gets_403(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_another_organization_gets_404(self):
        self.client.force_login(self.blue_admin)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_unknown_record_type_is_404(self):
        self.client.force_login(self.auditor)
        self.assertEqual(
            self.client.get(reverse("audit:record_history", args=["user", self.risk.pk])).status_code, 404)


class RequestIdTests(TestCase):
    def test_every_response_carries_a_request_id(self):
        r = self.client.get(reverse("accounts:login"))
        self.assertRegex(r["X-Request-ID"], r"^[0-9a-f]{32}$")

    def test_a_safe_incoming_id_is_kept(self):
        r = self.client.get(reverse("accounts:login"), HTTP_X_REQUEST_ID="abcd1234-trace")
        self.assertEqual(r["X-Request-ID"], "abcd1234-trace")

    def test_an_unsafe_incoming_id_is_replaced(self):
        r = self.client.get(reverse("accounts:login"), HTTP_X_REQUEST_ID="bad id with spaces")
        self.assertRegex(r["X-Request-ID"], r"^[0-9a-f]{32}$")
