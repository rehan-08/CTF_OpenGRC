"""Account management (architecture section 7.6): deactivate, reactivate, change role.

Order for every call: lookup inside the admin's organization (404), then the
admin role (403), then the rules below (409 or 400), then save and audit event.

Rules:
- Nobody deactivates their own account.
- The last active admin of an organization cannot be deactivated or demoted.
- Deactivation ends the user's sessions at once. Sign-offs and history stay.
- Reactivation clears any lockout.
"""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from core.audit import record
from core.models import User
from core.permissions import CAN_MANAGE_USERS
from core.scoping import get_scoped_or_404, scoped_queryset
from core.services.errors import Conflict, InvalidInput
from core.session_control import revoke_user_sessions

ADMIN = User.Role.ADMIN
MANAGE_ROLES = frozenset(CAN_MANAGE_USERS)


def _require_admin(actor):
    if actor.role not in MANAGE_ROLES:
        raise PermissionDenied


def _active_admins_locked(actor):
    return list(scoped_queryset(User, actor).select_for_update()
                .filter(role=ADMIN, is_active=True).order_by("pk"))


def update_user_active(actor, pk, *, active):
    with transaction.atomic():
        target = get_scoped_or_404(User, actor, pk=pk)     # 404 first
        _require_admin(actor)                              # then 403
        admins = _active_admins_locked(actor)
        target = scoped_queryset(User, actor).select_for_update().get(pk=target.pk)

        if active:
            if target.is_active:
                raise Conflict("This account is already active.")
        else:
            if target.pk == actor.pk:
                raise Conflict("You cannot deactivate your own account.")
            if not target.is_active:
                raise Conflict("This account is already deactivated.")
            if target.role == ADMIN and len(admins) <= 1:
                raise Conflict("The last active admin cannot be deactivated.")

        target.is_active = active
        if active:
            target.failed_login_count = 0
            target.first_failed_at = None
            target.locked_until = None
        target.save()
        if not active:
            revoke_user_sessions(target)
        record("user.reactivated" if active else "user.deactivated",
               actor=actor, organization=actor.organization, target=target)
    return target


def update_user_role(actor, pk, *, role):
    with transaction.atomic():
        target = get_scoped_or_404(User, actor, pk=pk)     # 404 first
        _require_admin(actor)                              # then 403
        if role not in User.Role.values:
            raise InvalidInput("Unknown role.")
        admins = _active_admins_locked(actor)
        target = scoped_queryset(User, actor).select_for_update().get(pk=target.pk)

        if target.role == role:
            raise Conflict("This user already has that role.")
        if target.role == ADMIN and role != ADMIN and target.is_active and len(admins) <= 1:
            raise Conflict("The last active admin cannot be demoted.")

        old = target.role
        target.role = role
        target.save(update_fields=["role"])
        record("user.role_changed", actor=actor, organization=actor.organization,
               target=target, old_role=old, new_role=role)
    return target
