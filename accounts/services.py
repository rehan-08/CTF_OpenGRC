"""Lockout and invite tokens (KAN-62)."""
import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import Invite, User

LOCKOUT_THRESHOLD = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
LOCKOUT_DURATION = timedelta(minutes=15)
INVITE_TTL = timedelta(days=7)


def hash_token(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_failed_login(user_pk, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user_pk)
        if user.first_failed_at is None or now - user.first_failed_at > LOCKOUT_WINDOW:
            user.first_failed_at = now
            user.failed_login_count = 0
        user.failed_login_count += 1
        if user.failed_login_count >= LOCKOUT_THRESHOLD:
            user.locked_until = now + LOCKOUT_DURATION
            user.failed_login_count = 0
            user.first_failed_at = None
        user.save(update_fields=["failed_login_count", "first_failed_at", "locked_until"])


def clear_failed_logins(user):
    if user.failed_login_count or user.first_failed_at or user.locked_until:
        user.failed_login_count = 0
        user.first_failed_at = None
        user.locked_until = None
        user.save(update_fields=["failed_login_count", "first_failed_at", "locked_until"])


def create_invite(*, organization, email, role, created_by, now=None):
    """Create an invite and return the raw token. The raw token is never stored."""
    now = now or timezone.now()
    raw = secrets.token_urlsafe(32)
    Invite.objects.create(
        organization=organization,
        email=email,
        role=role,
        created_by=created_by,
        token_hash=hash_token(raw),
        expires_at=now + INVITE_TTL,
    )
    return raw
