# Groq client (KAN-70)

`ai/client.py` is the only code that calls Groq. Feature code calls `client.run()`; it never imports `groq` itself.

```python
from ai import client

try:
    result = client.run(
        feature="test_step_drafter",
        inputs={...},                      # the prompt's listed inputs
        organization=request.user.organization,
        user=request.user,
        record_type="control",
        record_id=control.pk,
        labels=None,                       # the project type's labels, once that model exists
    )
except client.AIError as error:            # AINotConfigured or AIUnavailable
    messages.error(request, error.user_message)
else:
    show_suggestion(result.data)           # validated Pydantic object; nothing is saved yet
    # when the person accepts, edits or discards:
    # ai.runs.record_user_action(result.execution, ..., user=request.user)
```

## What `run()` does

1. Refuses a user from another organization, and raises `AINotConfigured` ("AI is not set up") when `GROQ_API_KEY` is empty. Nothing is logged in either case, because no call is made.
2. Loads the feature's latest prompt from `ai/prompts/` and fills it (KAN-72).
3. Looks up the reply schema for that exact prompt version in `ai/schemas.py`.
4. Sends it to Groq with strict JSON schema output, a 30-second timeout and SDK retries turned off.
5. Validates the reply again with the full Pydantic rules (lengths, counts, no repeats).
6. Writes one AI execution row whatever happened, with model, prompt version, tokens, time, result and raw output.

| Outcome | Logged as | Raises | Screen shows |
|---|---|---|---|
| Valid reply | `OK` | nothing, returns `AIResult` | the suggestion |
| Reply breaks the schema, or is empty | `INVALID_REPLY` (`SCHEMA_INVALID`, `EMPTY_REPLY`, `JSON_VALIDATE_FAILED`) | `AIInvalidReply` | AI is unavailable, try again |
| HTTP 429 | `RATE_LIMITED` (`HTTP_429`) | `AIUnavailable` | AI is unavailable, try again |
| Timeout, network, auth or other HTTP error | `FAILED` (`TIMEOUT`, `CONNECTION`, `AUTH`, `HTTP_<code>`) | `AIUnavailable` | AI is unavailable, try again |
| No `GROQ_API_KEY` | not logged | `AINotConfigured` | AI is not set up |

Retries on HTTP 429 and on invalid replies, the token estimate before sending, and pacing for background jobs come in KAN-71.

## Settings

| Setting | From `.env` | Default |
|---|---|---|
| `GROQ_API_KEY` | `GROQ_API_KEY` | empty: AI is off |
| `GROQ_MODEL` | `GROQ_MODEL` | `openai/gpt-oss-120b` |
| `GROQ_MODEL_FAST` (`run(..., fast=True)`) | `GROQ_MODEL_FAST` | `openai/gpt-oss-20b` |
| `AI_TIMEOUT_SECONDS` | not configurable | 30 |

Templates get `ai_configured` and `ai_not_set_up_message` from `ai.context_processors.ai_status`, to disable AI buttons when there is no key.

## Adding a schema

Add a Pydantic model to `ai/schemas.py` (subclass `StrictModel`) and register it in `SCHEMAS` under the prompt version id, for example `"issue_writer/v1"`. A test fails if any prompt file has no schema. Groq's strict mode needs every field listed as required and no extra fields; `groq_json_schema()` builds that shape from the model.

## Tests never call Groq

```python
from ai.fake import use_fake, reply, rate_limited, timeout

with use_fake(reply({...}), rate_limited()) as fake:
    ...
fake.calls[0]["user"]  # the prompt that would have been sent
```

`GroqTransport` itself is tested through the real SDK with its HTTP layer replaced by `httpx.MockTransport`, so the error mapping is checked without a network.
