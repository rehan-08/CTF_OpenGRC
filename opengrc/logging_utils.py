"""Request IDs for every log line and response (architecture section 13.2).

RequestIDMiddleware gives each request an ID, or keeps a safe incoming one, and
returns it in X-Request-ID. RequestIdFilter writes it on every log record made
while the request runs. Incoming IDs are kept only if they are 8 to 64 letters,
digits or dashes, so a client cannot inject text into the logs.
"""
import contextvars
import re
import uuid

_current = contextvars.ContextVar("request_id", default="-")
_SAFE = re.compile(r"[A-Za-z0-9-]{8,64}")


def current_request_id():
    return _current.get()


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.META.get("HTTP_X_REQUEST_ID", "")
        request_id = incoming if _SAFE.fullmatch(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = _current.set(request_id)
        try:
            response = self.get_response(request)
        finally:
            _current.reset(token)
        response["X-Request-ID"] = request_id
        return response


class RequestIdFilter:
    def filter(self, record):
        record.request_id = _current.get()
        return True
