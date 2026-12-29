"""Hard request-size limit (KAN-69).

Rejects a request whose declared body is larger than MAX_REQUEST_BYTES before
Django reads it. Requests with no declared length are not covered here; the
upload view also checks the file size. Production should cap the body at the
reverse proxy too.
"""
from django.conf import settings
from django.http import HttpResponse


class RequestSizeLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        declared = request.META.get("CONTENT_LENGTH")
        if declared:
            try:
                size = int(declared)
            except ValueError:
                return HttpResponse("Bad request.", status=400, content_type="text/plain")
            if size > settings.MAX_REQUEST_BYTES:
                return HttpResponse("The request is too large.", status=413, content_type="text/plain")
        return self.get_response(request)
