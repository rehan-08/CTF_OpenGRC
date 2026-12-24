"""AI run log screen (KAN-73): success, no sign-in, wrong role, other org, invalid input."""
import uuid

from django.test import TestCase, override_settings
from django.urls import reverse

from ai.models import AIExecution
from ai.runs import Result, UserAction, log_execution, record_user_action
from core.models import User
from core.tests.helpers import FAST_HASHERS, PASSWORD, make_org, make_user

F = AIExecution.Feature
R = User.Role


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class RunLogViewTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", R.AUDITOR)
        self.auditor.first_name, self.auditor.last_name = "Priya", "Venkat"
        self.auditor.save()
        self.blue_admin = make_user(self.blue, "admin@blue.example", R.ADMIN)
        self.run = log_execution(
            organization=self.kestrel, user=self.auditor, feature=F.ISSUE_WRITER,
            record_type="control_test", record_id=uuid.uuid4(), model="openai/gpt-oss-120b",
            prompt_version="issue_writer/v1", input_tokens=900, output_tokens=300,
            duration_ms=2100, result=Result.OK,
            raw_output='<script>alert("x")</script> 3 of 25 invoices',
        )
        self.failed = log_execution(
            organization=self.kestrel, user=self.auditor, feature=F.EVIDENCE_CHECKER,
            record_type="sample", model="openai/gpt-oss-20b", result=Result.RATE_LIMITED,
            error_code="HTTP_429",
        )
        self.blue_run = log_execution(
            organization=self.blue, user=self.blue_admin, feature=F.TEST_STEP_DRAFTER,
            record_type="control", model="openai/gpt-oss-120b", result=Result.OK,
            raw_output="blue heron output",
        )
        self.list_url = reverse("ai:run_list")
        self.detail_url = reverse("ai:run_detail", args=[self.run.pk])

    def sign_in(self, user):
        self.client.login(username=user.username, password=PASSWORD)

    def role_user(self, role):
        return make_user(self.kestrel, f"{role.value}@kestrel.example", role)

    # Success

    def test_audit_team_roles_see_the_log_and_a_run(self):
        for role in (R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.VIEWER):
            with self.subTest(role=role):
                self.sign_in(self.role_user(role))
                listing = self.client.get(self.list_url)
                self.assertEqual(listing.status_code, 200)
                self.assertContains(listing, "<td>Issue writer</td>", html=False)
                self.assertContains(listing, "<td>Rate-limited</td>", html=False)
                self.assertEqual(self.client.get(self.detail_url).status_code, 200)

    def test_detail_shows_every_field_and_who_acted(self):
        record_user_action(self.run, UserAction.EDITED, user=self.auditor)
        self.sign_in(self.auditor)
        r = self.client.get(self.detail_url)
        for text in ("openai/gpt-oss-120b", "issue_writer/v1", "900", "300", "2100 ms",
                     "OK", "Edited by Priya Venkat", "3 of 25 invoices"):
            self.assertContains(r, text)

    def test_raw_output_is_shown_as_text_never_html(self):
        self.sign_in(self.auditor)
        r = self.client.get(self.detail_url)
        self.assertNotContains(r, '<script>alert("x")</script>', html=False)
        self.assertContains(r, "&lt;script&gt;")

    def test_filters_narrow_the_list(self):
        self.sign_in(self.auditor)
        r = self.client.get(self.list_url, {"result": Result.RATE_LIMITED})
        self.assertContains(r, "<td>Evidence checker</td>", html=False)
        self.assertNotContains(r, "<td>Issue writer</td>", html=False)

    # Not signed in

    def test_anonymous_users_are_sent_to_login(self):
        for url in (self.list_url, self.detail_url):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse("accounts:login"), r["Location"])

    # Wrong role

    def test_business_users_get_403(self):
        self.sign_in(self.role_user(R.BUSINESS_USER))
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(self.client.get(self.detail_url).status_code, 403)

    # Other organization

    def test_other_organization_sees_none_of_kestrels_runs(self):
        self.sign_in(self.blue_admin)
        r = self.client.get(self.list_url)
        self.assertContains(r, "<td>Test step drafter</td>", html=False)
        self.assertContains(r, "admin@blue.example")
        self.assertNotContains(r, "<td>Issue writer</td>", html=False)
        self.assertNotContains(r, "<td>Evidence checker</td>", html=False)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)

    # Invalid input

    def test_unknown_filter_values_are_refused(self):
        self.sign_in(self.auditor)
        self.assertEqual(self.client.get(self.list_url, {"feature": "chat"}).status_code, 400)
        self.assertEqual(self.client.get(self.list_url, {"result": "MAYBE"}).status_code, 400)

    def test_unknown_run_and_bad_page_number(self):
        self.sign_in(self.auditor)
        missing = reverse("ai:run_detail", args=[uuid.uuid4()])
        self.assertEqual(self.client.get(missing).status_code, 404)
        self.assertEqual(self.client.get(self.list_url, {"page": "abc"}).status_code, 200)
