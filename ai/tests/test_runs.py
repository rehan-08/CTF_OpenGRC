import uuid

from django.test import TestCase

from ai.models import AIExecution
from ai.runs import Result, UserAction, log_execution, record_user_action
from core.models import User
from core.tests.helpers import make_control, make_org, make_user

F = AIExecution.Feature


class LogExecutionTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.kestrel, "P2P-02")

    def log(self, **overrides):
        values = {
            "organization": self.kestrel,
            "user": self.auditor,
            "feature": F.TEST_STEP_DRAFTER,
            "record_type": "control",
            "record_id": self.control.pk,
            "model": "openai/gpt-oss-120b",
            "prompt_version": "test_step_drafter/v1",
            "input_tokens": 812,
            "output_tokens": 240,
            "duration_ms": 1830,
            "result": Result.OK,
            "raw_output": '{"attributes": []}',
        }
        values.update(overrides)
        return log_execution(**values)

    def test_writes_every_field(self):
        run = self.log()
        run.refresh_from_db()
        self.assertEqual(run.organization, self.kestrel)
        self.assertEqual(run.user, self.auditor)
        self.assertEqual(run.feature, F.TEST_STEP_DRAFTER)
        self.assertEqual(run.record_id, self.control.pk)
        self.assertEqual(run.model, "openai/gpt-oss-120b")
        self.assertEqual(run.prompt_version, "test_step_drafter/v1")
        self.assertEqual((run.input_tokens, run.output_tokens, run.duration_ms), (812, 240, 1830))
        self.assertEqual(run.raw_output, '{"attributes": []}')
        self.assertEqual(run.user_action, UserAction.PENDING)
        self.assertIsNone(run.action_at)
        self.assertEqual(AIExecution._meta.db_table, "ai_execution")

    def test_failed_rate_limited_and_invalid_calls_are_logged_with_an_error_code(self):
        failed = self.log(result=Result.FAILED, error_code="TIMEOUT", raw_output="")
        limited = self.log(result=Result.RATE_LIMITED, error_code="HTTP_429", raw_output="")
        invalid = self.log(result=Result.INVALID_REPLY, error_code="SCHEMA_INVALID", raw_output="{")
        self.assertEqual(failed.error_code, "TIMEOUT")
        self.assertEqual(limited.result, Result.RATE_LIMITED)
        self.assertEqual(invalid.raw_output, "{")

    def test_failure_without_error_code_is_refused(self):
        with self.assertRaises(ValueError):
            self.log(result=Result.FAILED)

    def test_unknown_feature_or_result_is_refused(self):
        with self.assertRaises(ValueError):
            self.log(feature="chat_assistant")
        with self.assertRaises(ValueError):
            self.log(result="MAYBE")

    def test_system_job_may_have_no_user(self):
        self.assertIsNone(self.log(user=None).user)

    def test_needs_an_organization(self):
        with self.assertRaises(ValueError):
            self.log(organization=None, user=None)

    def test_user_from_another_organization_is_refused(self):
        with self.assertRaises(ValueError):
            self.log(user=self.blue_admin)
        self.assertEqual(AIExecution.objects.count(), 0)

    def test_rows_stay_inside_their_organization(self):
        self.log()
        self.log(organization=self.blue, user=self.blue_admin, record_id=uuid.uuid4())
        self.assertEqual(AIExecution.objects.for_org(self.kestrel).count(), 1)
        self.assertEqual(AIExecution.objects.for_org(self.blue).count(), 1)
        with self.assertRaises(ValueError):
            AIExecution.objects.for_org(None)

    def test_rows_cannot_be_deleted(self):
        run = self.log()
        with self.assertRaises(PermissionError):
            run.delete()
        with self.assertRaises(PermissionError):
            AIExecution.objects.all().delete()
        self.assertTrue(AIExecution.objects.filter(pk=run.pk).exists())


class RecordUserActionTests(TestCase):
    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.run = log_execution(
            organization=self.kestrel, user=self.auditor, feature=F.ISSUE_WRITER,
            record_type="control_test", model="openai/gpt-oss-120b", result=Result.OK,
        )

    def test_each_action_is_recorded_with_a_time(self):
        for action in (UserAction.ACCEPTED, UserAction.EDITED, UserAction.DISCARDED):
            with self.subTest(action=action):
                run = log_execution(
                    organization=self.kestrel, user=self.auditor, feature=F.ISSUE_WRITER,
                    record_type="control_test", model="m", result=Result.OK,
                )
                record_user_action(run, action, user=self.auditor)
                run.refresh_from_db()
                self.assertEqual(run.user_action, action)
                self.assertIsNotNone(run.action_at)
                self.assertEqual(run.action_by, self.auditor)

    def test_second_action_is_refused(self):
        record_user_action(self.run, UserAction.ACCEPTED, user=self.auditor)
        with self.assertRaises(ValueError):
            record_user_action(self.run, UserAction.DISCARDED, user=self.auditor)
        self.run.refresh_from_db()
        self.assertEqual(self.run.user_action, UserAction.ACCEPTED)

    def test_pending_is_not_an_action(self):
        with self.assertRaises(ValueError):
            record_user_action(self.run, UserAction.PENDING, user=self.auditor)

    def test_failed_call_has_nothing_to_accept(self):
        failed = log_execution(
            organization=self.kestrel, user=self.auditor, feature=F.ISSUE_WRITER,
            record_type="control_test", model="m", result=Result.FAILED, error_code="TIMEOUT",
        )
        with self.assertRaises(ValueError):
            record_user_action(failed, UserAction.ACCEPTED, user=self.auditor)

    def test_user_from_another_organization_gets_not_found(self):
        with self.assertRaises(AIExecution.DoesNotExist):
            record_user_action(self.run, UserAction.ACCEPTED, user=self.blue_admin)
        self.run.refresh_from_db()
        self.assertEqual(self.run.user_action, UserAction.PENDING)
