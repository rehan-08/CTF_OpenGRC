"""API client management (admin only) and signed-request verification."""
import secrets
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from core.audit import record
from core.models import User
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput
from integrations import crypto
from integrations.models import ApiClient


def _admin(user):
    if user.role != User.Role.ADMIN:
        raise PermissionDenied


def create_api_client(user, *, name):
    _admin(user)
    name = (name or "").strip()
    if not name or len(name) > 120:
        raise InvalidInput("A client name is 1 to 120 characters.")
    secret = crypto.new_secret()
    with transaction.atomic():
        client = ApiClient(organization=user.organization, name=name,
                           client_id=secrets.token_hex(12), secret_enc=crypto.encrypt(secret),
                           created_by=user)
        client.save()
        record("api_client.created", actor=user, organization=user.organization, target=client)
    return client, secret  # the secret is shown once, never stored in plain text


def rotate_secret(user, pk):
    _admin(user)
    with transaction.atomic():
        client = get_object_or_404(scoped_queryset(ApiClient, user).select_for_update(), pk=pk)
        if client.disabled_at:
            raise Conflict("A disabled client cannot be rotated.")
        secret = crypto.new_secret()
        client.previous_secret_enc = client.secret_enc
        client.previous_expires_at = timezone.now() + timedelta(seconds=crypto.ROTATION_OVERLAP_SECONDS)
        client.secret_enc = crypto.encrypt(secret)
        client.save()
        record("api_client.rotated", actor=user, organization=user.organization, target=client)
    return client, secret


def disable_api_client(user, pk):
    _admin(user)
    with transaction.atomic():
        client = get_object_or_404(scoped_queryset(ApiClient, user).select_for_update(), pk=pk)
        if client.disabled_at:
            raise Conflict("This client is already disabled.")
        client.disabled_at = timezone.now()
        client.save()
        record("api_client.disabled", actor=user, organization=user.organization, target=client)
    return client


def verify_signed_request(*, client_id, method, path, timestamp, signature, scope):
    """Return the client if the signature, time window, state and scope are all valid."""
    client = ApiClient.objects.filter(client_id=client_id).first()
    if client is None or client.disabled_at or client.scope != scope:
        return None
    if not crypto.timestamp_ok(timestamp) or not signature:
        return None
    now = timezone.now()
    candidates = [crypto.decrypt(client.secret_enc)]
    if client.previous_expires_at and client.previous_expires_at > now:
        candidates.append(crypto.decrypt(client.previous_secret_enc))
    for secret in candidates:
        expected = crypto.sign(secret, method, path, timestamp)
        if secrets.compare_digest(expected, signature):
            return client
    return None
