"""Errors the service layer raises. Views show them as form errors.

Not found and forbidden use Django's own Http404 and PermissionDenied, which
already render as 404 and 403.
"""


class ServiceError(Exception):
    """Base class. The message is safe to show to the user."""


class InvalidInput(ServiceError):
    """The request is well formed but the data is not allowed (400, or a form error)."""


class Conflict(ServiceError):
    """The record's current state does not allow this change (409)."""
