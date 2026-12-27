"""Groq client (KAN-70). Every test runs on the fake client or a mocked HTTP layer;
nothing here reaches Groq."""
import json

import httpx
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from ai import client, schemas
from ai.client import (
    AIInvalidReply,
    AINotConfigured,
    AIUnavailable,
    GroqTransport,
    TransportError,
)
from ai.context_processors import ai_status
from ai.fake import rate_limited, reply, timeout, use_fake
from ai.models import AIExecution
from ai.prompting import UNTRUSTED_RULE, all_prompt_files, parse
from ai.schemas import TestStepDraft, groq_json_schema
from core.models import User
from core.tests.helpers import make_control, make_org, make_user

Result = AIExecution.Result

STEP_INPUTS = {
    "control_title": "Invoice approval before payment",
    "control_description": "A manager approves each invoice in the payables system.",
    "control_frequency": "Many times a day",
    "control_nature": "Preventive",
    "control_method": "Manual",
    "covered_risks": "- An invoice is paid without approval",
}
GOOD = {
    "attributes": ["Invoice approved by a manager before payment",
                   "Approver is not the person who entered the invoice"],
    "evidence_to_request": ["Invoice PDF", "Approval email"],
    "population": "All supplier invoices paid between 1 April 2025 and 31 March 2026.",
}


@override_settings(GROQ_API_KEY="", GROQ_MODEL="openai/gpt-oss-120b",
                   GROQ_MODEL_FAST="openai/gpt-oss-20b", AI_TIMEOUT_SECONDS=30,
                   AI_RATE_LIMIT_RETRIES=0, AI_INVALID_REPLY_RETRIES=0)
class RunTests(TestCase):
    """One attempt per call; retries are tested in test_limits.py (KAN-71)."""

    def setUp(self):
        self.kestrel = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.kestrel, "priya@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.control = make_control(self.kestrel, "P2P-02")

    def run_step_drafter(self, **overrides):
        values = {
            "feature": "test_step_drafter", "inputs": STEP_INPUTS,
            "organization": self.kestrel, "user": self.auditor,
            "record_type": "control", "record_id": self.control.pk,
        }
        values.update(overrides)
        return client.run(**values)

    def only_row(self):
        self.assertEqual(AIExecution.objects.count(), 1)
        return AIExecution.objects.get()

    # Success

    def test_valid_reply_is_returned_validated_and_logged(self):
        with use_fake(reply(GOOD, input_tokens=812, output_tokens=240)):
            result = self.run_step_drafter()
        self.assertIsInstance(result.data, TestStepDraft)
        self.assertEqual(len(result.data.attributes), 2)
        row = self.only_row()
        self.assertEqual(result.execution, row)
        self.assertEqual(row.result, Result.OK)
        self.assertEqual(row.prompt_version, "test_step_drafter/v1")
        self.assertEqual(result.prompt_version, "test_step_drafter/v1")
        self.assertEqual(row.model, "openai/gpt-oss-120b")
        self.assertEqual((row.input_tokens, row.output_tokens), (812, 240))
        self.assertEqual(json.loads(row.raw_output), GOOD)
        self.assertEqual((row.record_type, row.record_id), ("control", self.control.pk))
        self.assertEqual(row.user_action, AIExecution.UserAction.PENDING)
        self.assertIsNotNone(row.duration_ms)

    def test_what_is_sent_to_groq(self):
        with use_fake(reply(GOOD)) as fake:
            self.run_step_drafter()
        call = fake.calls[0]
        self.assertEqual(call["model"], "openai/gpt-oss-120b")
        self.assertEqual(call["timeout"], 30)
        self.assertEqual(call["schema_name"], "test_step_drafter")
        self.assertEqual(call["json_schema"], groq_json_schema(TestStepDraft))
        self.assertTrue(call["system"].endswith(UNTRUSTED_RULE))
        self.assertIn('<data name="control_description"', call["user"])

    @override_settings(GROQ_MODEL="custom/big", GROQ_MODEL_FAST="custom/small")
    def test_model_names_come_from_settings(self):
        with use_fake(reply(GOOD), reply(GOOD)) as fake:
            self.run_step_drafter()
            self.run_step_drafter(fast=True)
        self.assertEqual([c["model"] for c in fake.calls], ["custom/big", "custom/small"])

    def test_project_type_labels_reach_the_prompt(self):
        with use_fake(reply(GOOD)) as fake:
            self.run_step_drafter(labels={"control": "Safeguard"})
        self.assertIn("Safeguard", fake.calls[0]["system"])

    # No key

    def test_no_key_raises_not_configured_and_logs_nothing(self):
        with self.assertRaises(AINotConfigured) as caught:
            self.run_step_drafter()
        self.assertEqual(caught.exception.user_message, "AI is not set up")
        self.assertEqual(AIExecution.objects.count(), 0)

    # Invalid replies

    def test_reply_that_breaks_the_schema_is_logged_as_invalid(self):
        bad_replies = {
            "one attribute": {**GOOD, "attributes": ["Only one"]},
            "seven attributes": {**GOOD, "attributes": [f"Check {n}" for n in range(7)]},
            "repeated attribute": {**GOOD, "attributes": ["Approved", "approved"]},
            "attribute too long": {**GOOD, "attributes": ["x" * 201, "Approved"]},
            "extra field": {**GOOD, "severity": "high"},
            "missing field": {k: v for k, v in GOOD.items() if k != "population"},
            "not json": "Sure! Here are the test steps:",
        }
        for label, bad in bad_replies.items():
            with self.subTest(label), use_fake(reply(bad)):
                with self.assertRaises(AIInvalidReply) as caught:
                    self.run_step_drafter()
                row = caught.exception.execution
                self.assertEqual((row.result, row.error_code),
                                 (Result.INVALID_REPLY, "SCHEMA_INVALID"))
                self.assertTrue(row.raw_output)
                self.assertEqual(caught.exception.user_message, "AI is unavailable, try again")

    def test_empty_reply(self):
        with use_fake(reply("")), self.assertRaises(AIInvalidReply) as caught:
            self.run_step_drafter()
        self.assertEqual(caught.exception.execution.error_code, "EMPTY_REPLY")

    # Groq failures

    def test_failures_are_logged_and_raise_unavailable(self):
        cases = [
            (rate_limited(), Result.RATE_LIMITED, "HTTP_429"),
            (timeout(), Result.FAILED, "TIMEOUT"),
            (TransportError(Result.FAILED, "HTTP_503"), Result.FAILED, "HTTP_503"),
        ]
        for error, result, code in cases:
            with self.subTest(code), use_fake(error):
                with self.assertRaises(AIUnavailable) as caught:
                    self.run_step_drafter()
                row = caught.exception.execution
                self.assertEqual((row.result, row.error_code), (result, code))
                self.assertEqual(row.raw_output, "")
                self.assertNotIsInstance(caught.exception, AIInvalidReply)

    def test_groq_schema_rejection_counts_as_an_invalid_reply(self):
        error = TransportError(Result.INVALID_REPLY, "JSON_VALIDATE_FAILED")
        with use_fake(error), self.assertRaises(AIInvalidReply):
            self.run_step_drafter()

    # Wrong organization

    def test_user_from_another_organization_is_refused_before_any_call(self):
        with use_fake() as fake, self.assertRaises(ValueError):
            self.run_step_drafter(user=self.blue_admin)
        self.assertEqual(fake.calls, [])
        self.assertEqual(AIExecution.objects.count(), 0)


def groq_reply(content, status=200, headers=None):
    body = {
        "id": "chatcmpl-1", "object": "chat.completion", "created": 0,
        "model": "openai/gpt-oss-120b",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 321, "completion_tokens": 54, "total_tokens": 375},
    }
    return httpx.Response(status, json=body, headers=headers or {})


def groq_error(status, code="", message="error", headers=None):
    body = {"error": {"message": message, "type": "invalid_request_error", "code": code}}
    return httpx.Response(status, json=body, headers=headers or {})


class GroqTransportTests(SimpleTestCase):
    """The real SDK, with its HTTP layer replaced, so error mapping is tested without Groq."""

    def complete(self, handler):
        self.requests = []

        def record(request):
            self.requests.append(request)
            return handler(request)

        http = httpx.Client(transport=httpx.MockTransport(record))
        return GroqTransport("gsk_test", http_client=http).complete(
            model="openai/gpt-oss-120b", system="system words", user="user words",
            schema_name="test_step_drafter", json_schema=groq_json_schema(TestStepDraft),
            timeout=30,
        )

    def test_success_sends_strict_schema_and_reads_usage(self):
        raw = self.complete(lambda request: groq_reply(json.dumps(GOOD)))
        self.assertEqual(json.loads(raw.text), GOOD)
        self.assertEqual((raw.input_tokens, raw.output_tokens), (321, 54))
        sent = json.loads(self.requests[0].content)
        self.assertEqual(sent["model"], "openai/gpt-oss-120b")
        self.assertEqual([m["role"] for m in sent["messages"]], ["system", "user"])
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertIs(sent["response_format"]["json_schema"]["strict"], True)
        self.assertEqual(self.requests[0].headers["authorization"], "Bearer gsk_test")
        self.assertEqual(len(self.requests), 1)  # SDK retries are off

    def assert_maps(self, handler, result, code):
        with self.assertRaises(TransportError) as caught:
            self.complete(handler)
        self.assertEqual((caught.exception.result, caught.exception.code), (result, code))
        self.assertEqual(len(self.requests), 1)
        return caught.exception

    def test_429_keeps_retry_after(self):
        error = self.assert_maps(
            lambda r: groq_error(429, "rate_limit_exceeded", headers={"retry-after": "7"}),
            Result.RATE_LIMITED, "HTTP_429")
        self.assertEqual(error.retry_after, 7.0)

    def test_status_errors(self):
        self.assert_maps(lambda r: groq_error(400, "json_validate_failed"),
                         Result.INVALID_REPLY, "JSON_VALIDATE_FAILED")
        self.assert_maps(lambda r: groq_error(400, "invalid_request"), Result.FAILED, "HTTP_400")
        self.assert_maps(lambda r: groq_error(401, "invalid_api_key"), Result.FAILED, "AUTH")
        self.assert_maps(lambda r: groq_error(503), Result.FAILED, "HTTP_503")

    def test_network_errors(self):
        def slow(request):
            raise httpx.ReadTimeout("too slow", request=request)

        def down(request):
            raise httpx.ConnectError("no route", request=request)

        self.assert_maps(slow, Result.FAILED, "TIMEOUT")
        self.assert_maps(down, Result.FAILED, "CONNECTION")


class SchemaTests(SimpleTestCase):
    def test_every_prompt_version_has_a_schema(self):
        for path in all_prompt_files():
            version_id = parse(path).version_id
            with self.subTest(version_id):
                self.assertIn(version_id, schemas.SCHEMAS)

    def test_groq_schema_meets_strict_mode_rules(self):
        for version_id, model in schemas.SCHEMAS.items():
            schema = groq_json_schema(model)
            objects = [schema, *schema.get("$defs", {}).values()]
            for node in objects:
                with self.subTest(version_id):
                    self.assertIs(node["additionalProperties"], False)
                    self.assertEqual(sorted(node["required"]), sorted(node["properties"]))
            text = json.dumps(schema)
            for keyword in ("maxItems", "maxLength", "minItems", '"title"'):
                self.assertNotIn(keyword, text)

    def test_unknown_prompt_version_has_no_schema(self):
        with self.assertRaises(LookupError):
            schemas.schema_for("test_step_drafter/v99")


class ContextProcessorTests(SimpleTestCase):
    def test_templates_know_whether_ai_is_set_up(self):
        request = RequestFactory().get("/")
        with override_settings(GROQ_API_KEY=""):
            self.assertEqual(ai_status(request),
                             {"ai_configured": False, "ai_not_set_up_message": "AI is not set up"})
        with override_settings(GROQ_API_KEY="gsk_test"):
            self.assertTrue(ai_status(request)["ai_configured"])
