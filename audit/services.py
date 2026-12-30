"""Audit use cases (KAN-59, services layer).

Views call these functions. Each one:
  1. finds the record through core.scoping (another organization's record is 404),
  2. checks the role (403),
  3. saves through the model's own rules (a broken rule is 400),
  4. writes the change and its audit event in one transaction (architecture D12),
  5. on update, locks the row and refuses a stale version (409).

Project types still save in their view; they move here in the next ticket.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404

from audit.models import ControlTest, Issue, Objective, Result, Risk, Sample
from core.audit import record
from core.models import User
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput
from notifications.services import assign_action

R = User.Role
WRITE_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})

OBJECTIVE_EDITABLE = ("code", "title", "description")
RISK_EDITABLE = ("title", "description", "likelihood", "impact", "owner")
TEST_EDITABLE = ("result", "notes", "performed_on")
ISSUE_EDITABLE = ("title", "description", "severity", "status", "owner", "due_date")


def _require(user, roles):
    if user.role not in roles:
        raise PermissionDenied


def _in_my_organization(user, obj):
    """A record from another organization is 404, the same answer as a missing one."""
    if obj.organization_id != user.organization_id:
        raise Http404("Not found")


def _check_owner(owner):
    if owner is not None and not owner.is_active:
        raise InvalidInput("The owner must be an active user.")


def _message(error):
    if hasattr(error, "message_dict"):
        return "; ".join(f"{field}: {' '.join(msgs)}" for field, msgs in error.message_dict.items())
    return " ".join(error.messages)


def _short(value):
    """Text for the history. A related record is stored as its id, never its text (no emails)."""
    if value is None:
        return ""
    if hasattr(value, "_meta"):
        value = value.pk
    text = str(value)
    return text if len(text) <= 200 else text[:197] + "..."


def _history(old, obj, changed):
    return {
        field: {"old": _short(old.get(field)), "new": _short(getattr(obj, field))}
        for field in changed
    }


def _write(user, obj, verb, action, *, after=None, changes=None):
    """Save the record and its audit event together. The model's rules run in save()."""
    try:
        with transaction.atomic():
            obj.save()
            if after is not None:
                after(obj)
            extra = {"changes": changes} if changes else {}
            record(f"audit.{action}.{verb}", actor=user, organization=user.organization,
                   target=obj, **extra)
    except ValidationError as error:
        raise InvalidInput(_message(error)) from error
    except IntegrityError as error:
        raise Conflict("A record with this code already exists in this project.") from error
    except ValueError as error:
        raise InvalidInput(str(error)) from error
    return obj


def _create(user, obj, action, *, after=None, custom_values=None):
    _require(user, WRITE_ROLES)
    obj.organization = user.organization
    if custom_values is not None:
        obj.custom_values = custom_values
    return _write(user, obj, "created", action, after=after)


def _update(user, model, pk, *, expected_version, changes, editable, action, custom_values=None):
    with transaction.atomic():
        # Lookup first (404). The row is locked, so a concurrent edit waits here
        # and then sees the new version.
        obj = get_object_or_404(scoped_queryset(model, user).select_for_update(), pk=pk)
        _require(user, WRITE_ROLES)  # then the role (403)
        try:
            expected = int(expected_version)
        except (TypeError, ValueError):
            raise InvalidInput("The form is missing its version. Reload the page and try again.")
        if expected != obj.version:
            raise Conflict("This record was changed by someone else. Reload the page and try again.")
        unknown = set(changes) - set(editable)
        if unknown:
            raise InvalidInput(f"These fields cannot be changed: {', '.join(sorted(unknown))}.")
        if changes.get("owner") is not None:
            _check_owner(changes["owner"])

        old, changed = {}, []
        for field, value in changes.items():
            current = getattr(obj, field)
            if current != value:
                old[field] = current
                setattr(obj, field, value)
                changed.append(field)
        if custom_values is not None and custom_values != obj.custom_values:
            old["custom_values"] = obj.custom_values
            obj.custom_values = custom_values
            changed.append("custom_values")
        if not changed:
            return obj
        return _write(user, obj, "updated", action, changes=_history(old, obj, changed))


# Objectives

def create_objective(user, *, project, code, title, description="", custom_values=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    return _create(user, Objective(project=project, code=code, title=title,
                                   description=description),
                   "objective", custom_values=custom_values)


def update_objective(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Objective, pk, expected_version=expected_version, changes=changes,
                   editable=OBJECTIVE_EDITABLE, action="objective", custom_values=custom_values)


# Risks

def create_risk(user, *, project, code, title, likelihood, impact, description="", owner=None,
                objective=None, controls=(), custom_values=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    _check_owner(owner)
    chosen = list(controls)
    risk = Risk(project=project, code=code, title=title, description=description,
                likelihood=likelihood, impact=impact, owner=owner, objective=objective)

    def attach(saved):
        saved.set_controls(chosen)   # also checks each control is in this organization

    return _create(user, risk, "risk", after=attach, custom_values=custom_values)


def update_risk(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Risk, pk, expected_version=expected_version, changes=changes,
                   editable=RISK_EDITABLE, action="risk", custom_values=custom_values)


# Control tests (the tester is always the signed-in user)

def create_control_test(user, *, control, round, result=Result.NOT_TESTED,
                        notes="", performed_on=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, control)
    test = ControlTest(control=control, round=round, tester=user, result=result,
                       notes=notes, performed_on=performed_on)
    return _create(user, test, "control_test")


def update_control_test(user, pk, *, expected_version, **changes):
    return _update(user, ControlTest, pk, expected_version=expected_version, changes=changes,
                   editable=TEST_EDITABLE, action="control_test")


# Samples

def create_sample(user, *, control_test, evidence, sample_ref, result=Result.NOT_TESTED, notes=""):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, control_test)
    _in_my_organization(user, evidence)
    sample = Sample(control_test=control_test, evidence=evidence, sample_ref=sample_ref,
                    result=result, notes=notes)
    return _create(user, sample, "sample")


# Issues

def create_issue(user, *, project, title, severity, control=None, description="",
                 status=Issue.Status.OPEN, owner=None, due_date=None, custom_values=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    _check_owner(owner)
    issue = Issue(project=project, control=control, title=title, description=description,
                  severity=severity, status=status, owner=owner, due_date=due_date)
    return _create(user, issue, "issue", custom_values=custom_values)


def update_issue(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Issue, pk, expected_version=expected_version, changes=changes,
                   editable=ISSUE_EDITABLE, action="issue", custom_values=custom_values)


# Actions (under an issue; the owner is emailed after the commit, through the worker)

def create_action(user, *, issue, owner, title, due_date):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, issue)
    try:
        with transaction.atomic():
            action = assign_action(organization=user.organization, owner=owner,
                                   title=title, due_date=due_date, issue=issue)
            record("audit.action.created", actor=user, organization=user.organization,
                   target=action)
    except ValueError as error:
        raise InvalidInput(str(error)) from error
    return action
