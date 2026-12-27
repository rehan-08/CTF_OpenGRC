"""Free-tier limits (KAN-71): 429 retries, invalid-reply retry, token estimate, pacing.
Every test runs on the fake client with a fake clock; nothing waits or calls Groq."""
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from ai import client
from ai.client import AIInvalidReply, AIUnavailable, TokenPacer, TransportError, estimate_tokens
from ai.fake import rate_limited, reply, timeout, use_fake
from ai.models import AIExecution
from ai.tests.test_client import GOOD, STEP_INPUTS
from core.models import User
from core.tests.helpers import make_control, make_org, make_user

Result = AIExecution.Result


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@override_settings(GROQ_API_KEY="", AI_RATE_LIMIT_RETRIES=2, AI_INVALID_REPLY_RETRIES=1,
                   AI_MAX_RETRY_WAIT_SECONDS=10, AI_TOKENS_PER_MINUTE=8000)
class RetryTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.control = make_control(self.org, "P2P-02")
        self.slept = []
        patcher = mock.patch.object(client, "_sleep", self.slept.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_drafter(self, **overrides):
        values = {"feature": "test_step_drafter", "inputs": STEP_INPUTS,
                  "organization": self.org, "user": self.auditor,
                  "record_type": "control", "record_id": self.control.pk}
        values.update(overrides)
        return client.run(**values)

    def results(self):
        return list(AIExecution.objects.order_by("created_at").values_list("result", "error_code"))

    # HTTP 429

    def test_429_waits_as_groq_says_then_succeeds(self):
        with use_fake(rate_limited(retry_after=3), reply(GOOD)) as fake:
            result = self.run_drafter()
        self.assertEqual(result.execution.result, Result.OK)
        self.assertEqual(self.slept, [3])
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(self.results(), [(Result.RATE_LIMITED, "HTTP_429"), (Result.OK, "")])

    def test_429_without_retry_after_backs_off_2_then_4_seconds(self):
        with use_fake(rate_limited(None), rate_limited(None), reply(GOOD)):
            self.run_drafter()
        self.assertEqual(self.slept, [2.0, 4.0])

    def test_at_most_two_retries_then_unavailable(self):
        with use_fake(rate_limited(1), rate_limited(1), rate_limited(1)) as fake:
            with self.assertRaises(AIUnavailable) as caught:
                self.run_drafter()
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(self.slept, [1, 1])
        self.assertEqual(caught.exception.user_message, "AI is unavailable, try again")
        self.assertEqual([r for r, _ in self.results()], [Result.RATE_LIMITED] * 3)

    def test_long_wait_is_not_taken_on_a_screen(self):
        with use_fake(rate_limited(30)) as fake, self.assertRaises(AIUnavailable):
            self.run_drafter()
        self.assertEqual((len(fake.calls), self.slept), (1, []))

    def test_background_jobs_may_wait_longer(self):
        with use_fake(rate_limited(30), reply(GOOD)):
            self.run_drafter(max_wait=60)
        self.assertEqual(self.slept, [30])

    # Invalid replies

    def test_invalid_reply_gets_one_retry(self):
        with use_fake(reply("not json"), reply(GOOD)) as fake:
            result = self.run_drafter()
        self.assertEqual(result.execution.result, Result.OK)
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(self.slept, [])
        self.assertEqual(self.results(),
                         [(Result.INVALID_REPLY, "SCHEMA_INVALID"), (Result.OK, "")])

    def test_second_invalid_reply_is_an_error(self):
        with use_fake(reply({**GOOD, "attributes": ["one"]}), reply("")) as fake:
            with self.assertRaises(AIInvalidReply) as caught:
                self.run_drafter()
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(caught.exception.execution.error_code, "EMPTY_REPLY")

    def test_groq_schema_rejection_is_retried_like_an_invalid_reply(self):
        rejected = TransportError(Result.INVALID_REPLY, "JSON_VALIDATE_FAILED")
        with use_fake(rejected, reply(GOOD)):
            self.assertEqual(self.run_drafter().execution.result, Result.OK)

    def test_retry_budgets_are_separate(self):
        with use_fake(rate_limited(1), reply("not json"), rate_limited(1), reply(GOOD)) as fake:
            self.run_drafter()
        self.assertEqual(len(fake.calls), 4)

    # Other failures

    def test_timeout_is_not_retried(self):
        with use_fake(timeout()) as fake, self.assertRaises(AIUnavailable):
            self.run_drafter()
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.results(), [(Result.FAILED, "TIMEOUT")])

    # Token estimate

    def test_prompt_too_large_for_a_minute_is_never_sent(self):
        huge = {**STEP_INPUTS, "control_description": "x" * 30_000}
        with use_fake() as fake, self.assertRaises(AIUnavailable):
            self.run_drafter(inputs=huge)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.results(), [(Result.FAILED, "TOO_LARGE")])

    def test_pacer_is_told_the_tokens_actually_used(self):
        pacer = mock.Mock(spec=TokenPacer)
        with use_fake(reply(GOOD, input_tokens=900, output_tokens=300)):
            self.run_drafter(pacer=pacer)
        estimate = pacer.wait_for.call_args.args[0]
        self.assertGreater(estimate, 0)
        pacer.record.assert_called_once_with(1200)


class EstimateTests(SimpleTestCase):
    def test_characters_over_4_plus_20_percent(self):
        self.assertEqual(estimate_tokens("x" * 400), 120)
        self.assertEqual(estimate_tokens("x" * 200, "y" * 200), 120)
        self.assertEqual(estimate_tokens("abc"), 1)  # rounded up
        self.assertEqual(estimate_tokens(""), 0)


class TokenPacerTests(SimpleTestCase):
    def pacer(self, limit=8000):
        self.clock = FakeClock()
        return TokenPacer(limit, clock=self.clock, sleep=self.clock.sleep)

    def test_no_wait_while_under_the_limit(self):
        pacer = self.pacer()
        for _ in range(5):
            pacer.wait_for(1500)
            pacer.record(1500)
        self.assertEqual(self.clock.slept, [])

    def test_waits_until_the_oldest_call_leaves_the_minute(self):
        pacer = self.pacer()
        pacer.record(5000)
        self.clock.now = 20
        pacer.wait_for(4000)
        self.assertEqual(self.clock.now, 60)

    def test_25_samples_stay_under_8000_a_minute_and_take_about_5_minutes(self):
        pacer = self.pacer()
        times = []
        for _ in range(25):
            pacer.wait_for(1500)
            pacer.record(1500)
            times.append(self.clock.now)
        for start in times:
            in_window = sum(1500 for t in times if start <= t < start + 60)
            self.assertLessEqual(in_window, 8000)
        self.assertGreaterEqual(times[-1], 240)
        self.assertLessEqual(times[-1], 300)

    def test_a_call_bigger_than_the_limit_is_refused(self):
        with self.assertRaises(ValueError):
            self.pacer().wait_for(9000)
