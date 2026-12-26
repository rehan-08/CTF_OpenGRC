"""Fake Groq client for tests (KAN-70). CI and unit tests never call Groq.

    with use_fake(reply({"attributes": [...], ...})) as fake:
        result = client.run(...)
    fake.calls[0]["user"]   # the prompt that would have been sent

Queue one item per expected call: a dict or string becomes a reply, a
TransportError is raised as if Groq had failed. A call with nothing queued
fails the test loudly.
"""
from __future__ import annotations

import json
from contextlib import contextmanager

from ai import client
from ai.client import RawReply, TransportError
from ai.models import AIExecution

Result = AIExecution.Result


def reply(data, *, input_tokens: int = 500, output_tokens: int = 150) -> RawReply:
    text = data if isinstance(data, str) else json.dumps(data)
    return RawReply(text=text, input_tokens=input_tokens, output_tokens=output_tokens)


def rate_limited(retry_after: float | None = 2.0) -> TransportError:
    return TransportError(Result.RATE_LIMITED, "HTTP_429", retry_after=retry_after)


def timeout() -> TransportError:
    return TransportError(Result.FAILED, "TIMEOUT")


class FakeTransport:
    def __init__(self, *queue):
        self.queue = list(queue)
        self.calls: list[dict] = []

    def complete(self, **call):
        self.calls.append(call)
        if not self.queue:
            raise AssertionError("FakeTransport: an AI call was made with no reply queued")
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, RawReply) else reply(item)


@contextmanager
def use_fake(*queue):
    fake = FakeTransport(*queue)
    previous = client._transport_override
    client._transport_override = fake
    try:
        yield fake
    finally:
        client._transport_override = previous
