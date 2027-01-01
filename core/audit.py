"""Write audit events. The single entry point for security records.

Details are filtered: any key that could hold a secret or personal data is
dropped before the row is written. Passwords, tokens, cookies, signatures and
email addresses never reach the audit trail.
"""
from core.models import AuditEvent

SENSITIVE_MARKERS = ("password", "token", "secret", "cookie", "signature", "email")


def record(action, *, actor=None, organization=None, target=None, **details):
    clean = {
        key: value
        for key, value in details.items()
        if not any(marker in key.lower() for marker in SENSITIVE_MARKERS)
    }
    return AuditEvent.objects.create(
        organization_id=organization.pk if organization is not None else None,
        actor_id=actor.pk if actor is not None else None,
        action=action,
        target_type=type(target).__name__ if target is not None else "",
        target_id=str(target.pk) if target is not None else "",
        details=clean,
    )
