"""Control use cases (services layer, KAN-59 core modules).

Each public function is one use case: it checks the organization and the role,
does the work, and writes an audit event. Views only call these functions.
"""
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404

from core.audit import record
from core.models import Control, User
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput

R = User.Role
SEE_ALL_CONTROLS = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.VIEWER})
from core.scoping import visible_projects

WRITE_CONTROLS = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})
EDITABLE_FIELDS = ("code", "title", "owner")


def _visible_controls(user):
    queryset = scoped_queryset(Control, user).select_related("owner", "project")
    if user.role not in SEE_ALL_CONTROLS:
        queryset = queryset.filter(owner=user)  # business users: their own controls only
    else:
        queryset = queryset.filter(project__in=visible_projects(user))  # T4: members only
    return queryset


def _require_write(user):
    if user.role not in WRITE_CONTROLS:
        raise PermissionDenied


def _owner_ok(user, owner):
    return owner is None or (owner.organization_id == user.organization_id and owner.is_active)


def list_controls(user):
    return _visible_controls(user)


def get_control(user, pk):
    # Another organization's control, or one this user may not see: 404 (R4).
    return get_object_or_404(_visible_controls(user), pk=pk)


def create_control(user, *, project, code, title, owner=None):
    _require_write(user)
    if project.organization_id != user.organization_id:
        raise Http404("Not found")
    if not _owner_ok(user, owner):
        raise InvalidInput("The owner must be an active user in this organization.")
    try:
        with transaction.atomic():
            control = Control(organization=user.organization, project=project,
                              code=code, title=title, owner=owner)
            control.save()
            record("control.created", actor=user, organization=user.organization,
                   target=control)
    except IntegrityError:
        raise Conflict("A control with this code already exists in this project.")
    return control


def _text(value):
    """History text: a related record is stored as its id, never its text."""
    if value is None:
        return ""
    if hasattr(value, "_meta"):
        value = value.pk
    text = str(value)
    return text if len(text) <= 200 else text[:197] + "..."


def update_control(user, pk, *, expected_version, **changes):
    control = get_control(user, pk)  # 404 first
    _require_write(user)              # then 403
    try:
        expected = int(expected_version)
    except (TypeError, ValueError):
        raise InvalidInput("The form is missing its version. Reload the page and try again.")
    if expected != control.version:
        raise Conflict("This control was changed by someone else. Reload the page and try again.")
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:
        raise InvalidInput(f"These fields cannot be changed: {', '.join(sorted(unknown))}.")
    if not _owner_ok(user, changes.get("owner", control.owner)):
        raise InvalidInput("The owner must be an active user in this organization.")

    changed, old = [], {}
    for field, value in changes.items():
        if getattr(control, field) != value:
            old[field] = getattr(control, field)
            setattr(control, field, value)
            changed.append(field)
    if not changed:
        return control
    try:
        with transaction.atomic():
            control.save()
            record("control.updated", actor=user, organization=user.organization,
                   target=control, changes={f: {'old': _text(old[f]), 'new': _text(getattr(control, f))} for f in changed})
    except IntegrityError:
        raise Conflict("A control with this code already exists in this project.")
    return control
