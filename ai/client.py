"""The only module that calls Groq (KAN-70).

Feature code calls run(). It loads and fills the feature's versioned prompt,
sends it to Groq with a strict JSON schema, validates the reply again with
Pydantic, and writes one AI execution row whatever happens. It never saves
anything else: the caller shows the suggestion and a person accepts it.

    result = client.run(
        feature="test_step_drafter",
        inputs={...},
        organization=request.user.organization,
        user=request.user,
        record_type="control",
        record_id=control.pk,
    )
    result.data       # a validated TestStepDraft
    result.execution  # the AIExecution row, for record_user_action later

Errors for the screen:
    AINotConfigured  no GROQ_API_KEY: show "AI is not set up"
    AIUnavailable    Groq failed or replied badly: show "AI is unavailable, try again"
Both carry .user_message. Neither should ever stop the rest of the screen working.

Retries on HTTP 429 and invalid replies, the token estimate and pacing are
added in KAN-71; this module makes one attempt and reports what happened.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from django.conf import settings
from pydantic import BaseModel, ValidationError

from ai import prompting, runs, schemas
from ai.models import AIExecution

Result = AIExecution.Result


class AIError(Exception):
    user_message = "AI is unavailable, try again"


class AINotConfigured(AIError):
    user_message = "AI is not set up"


class AIUnavailable(AIError):
    def __init__(self, execution: AIExecution, message: str = ""):
        super().__init__(message or f"{execution.result} {execution.error_code}")
        self.execution = execution


class AIInvalidReply(AIUnavailable):
    """The reply did not match the feature's schema."""


@dataclass(frozen=True)
class RawReply:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class TransportError(Exception):
    """A failed call, already classified for the AI run log."""

    def __init__(self, result: str, code: str, *, retry_after: float | None = None):
        super().__init__(f"{result} {code}")
        self.result = result
        self.code = code
        self.retry_after = retry_after


class Transport(Protocol):
    def complete(self, *, model: str, system: str, user: str, schema_name: str,
                 json_schema: dict, timeout: float) -> RawReply: ...


@dataclass(frozen=True)
class AIResult:
    data: BaseModel
    execution: AIExecution

    @property
    def prompt_version(self) -> str:
        return self.execution.prompt_version


class GroqTransport:
    """Calls Groq through the official SDK. SDK retries are off: KAN-71 owns retries."""

    def __init__(self, api_key: str, http_client=None):
        self.api_key = api_key
        self.http_client = http_client  # tests pass an httpx client with a mock transport

    def complete(self, *, model, system, user, schema_name, json_schema, timeout):
        import groq

        client = groq.Groq(api_key=self.api_key, timeout=timeout, max_retries=0,
                           http_client=self.http_client)
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": json_schema},
                },
            )
        except groq.RateLimitError as exc:
            raise TransportError(Result.RATE_LIMITED, "HTTP_429",
                                 retry_after=_retry_after(exc.response)) from exc
        except groq.APITimeoutError as exc:  # subclass of APIConnectionError: check first
            raise TransportError(Result.FAILED, "TIMEOUT") from exc
        except groq.APIConnectionError as exc:
            raise TransportError(Result.FAILED, "CONNECTION") from exc
        except groq.AuthenticationError as exc:
            raise TransportError(Result.FAILED, "AUTH") from exc
        except groq.BadRequestError as exc:
            if _error_code(exc) == "json_validate_failed":
                raise TransportError(Result.INVALID_REPLY, "JSON_VALIDATE_FAILED") from exc
            raise TransportError(Result.FAILED, "HTTP_400") from exc
        except groq.APIStatusError as exc:
            raise TransportError(Result.FAILED, f"HTTP_{exc.status_code}") from exc

        usage = getattr(response, "usage", None)
        return RawReply(
            text=(response.choices[0].message.content or "") if response.choices else "",
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
        )


def _error_code(exc) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict) and error.get("code"):
            return str(error["code"])
    return "json_validate_failed" if "json_validate_failed" in str(exc) else ""


def _retry_after(response) -> float | None:
    try:
        return float(response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return None


# Tests swap in ai.fake.FakeTransport with ai.fake.use_fake(); nothing else sets this.
_transport_override: Transport | None = None


def is_configured() -> bool:
    return bool(settings.GROQ_API_KEY) or _transport_override is not None


def _transport() -> Transport:
    if _transport_override is not None:
        return _transport_override
    if not settings.GROQ_API_KEY:
        raise AINotConfigured("GROQ_API_KEY is not set")
    return GroqTransport(settings.GROQ_API_KEY)


def run(*, feature: str, inputs: dict, organization, record_type: str, user=None,
        record_id=None, labels: dict | None = None, prompt_version: int | None = None,
        fast: bool = False) -> AIResult:
    """One AI call for one feature. Raises AINotConfigured or AIUnavailable."""
    if user is not None and user.organization_id != organization.pk:
        raise ValueError("The user belongs to another organization.")
    transport = _transport()  # before any work, so a missing key costs nothing

    prompt = prompting.load(feature, prompt_version)
    rendered = prompting.render(prompt, inputs=inputs, labels=labels)
    schema = schemas.schema_for(rendered.version_id)
    model = settings.GROQ_MODEL_FAST if fast else settings.GROQ_MODEL

    def log(**fields):
        return runs.log_execution(
            organization=organization, user=user, feature=feature,
            record_type=record_type, record_id=record_id, model=model,
            prompt_version=rendered.version_id, **fields,
        )

    started = time.monotonic()
    try:
        reply = transport.complete(
            model=model, system=rendered.system, user=rendered.user, schema_name=feature,
            json_schema=schemas.groq_json_schema(schema),
            timeout=settings.AI_TIMEOUT_SECONDS,
        )
    except TransportError as exc:
        execution = log(result=exc.result, error_code=exc.code, duration_ms=_ms(started))
        error = AIInvalidReply if exc.result == Result.INVALID_REPLY else AIUnavailable
        raise error(execution) from exc

    measured = {
        "duration_ms": _ms(started),
        "input_tokens": reply.input_tokens,
        "output_tokens": reply.output_tokens,
        "raw_output": reply.text,
    }
    try:
        data = schema.model_validate_json(reply.text)
    except ValidationError as exc:
        code = "EMPTY_REPLY" if not reply.text.strip() else "SCHEMA_INVALID"
        execution = log(result=Result.INVALID_REPLY, error_code=code, **measured)
        raise AIInvalidReply(execution) from exc

    return AIResult(data=data, execution=log(result=Result.OK, **measured))


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
