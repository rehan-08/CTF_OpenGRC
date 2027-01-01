"""Audit use cases (KAN-59, services layer).

Every public write function:
  1. finds the record through core.scoping (another organization's record is 404),
  2. checks the role (403),
  3. checks the version (409),
  4. checks the data (400) and the state (409),
  5. saves and writes the audit event in one transaction (architecture D12).

Issue and action status changes all go through _transition, so they follow the
same steps. core/tests/test_service_rules.py checks that every write records an
audit event.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit.models import Action, ControlTest, Issue, Objective, Result, Risk, Sample
from core.audit import record
from core.custom_fields import validate_definitions
from core.models import AuditEvent, Control, Evidence, ProjectType, User
from core.scoping import restore_scoped, scoped_queryset
from core.services.errors import Conflict, InvalidInput
from notifications.services import assign_action, notify_assigned, notify_issue_published
from testing.models import SignOff

R = User.Role
READ_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.VIEWER})
WRITE_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})
DELETE_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER})
ADMIN_ROLES = frozenset({R.ADMIN})
PUBLISH_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER})
SUBMIT_ROLES = frozenset({R.BUSINESS_USER})

ISSUE_TEXT = ("condition", "criteria", "cause", "effect", "recommendation")
PUBLISH_REQUIRED = (
    ("condition", "condition"), ("criteria", "criteria"), ("cause", "cause"),
    ("effect", "effect"), ("recommendation", "recommendation"),
    ("severity", "severity"), ("owner", "owner"),
)

EDITABLE = {
    "objective": ("code", "title", "description"),
    "risk": ("title", "description", "likelihood", "impact", "owner"),
    "control_test": ("result", "notes", "performed_on"),
    "sample": ("sample_ref", "result", "notes"),
    "issue": ("title", "description", *ISSUE_TEXT, "date_found", "severity", "owner", "due_date"),
    "action": ("title", "due_date", "owner"),
    "project_type": ("name", "code", "control_label", "rating_scale",
                     "testing_rounds", "labels", "custom_fields"),
}

MODELS = {
    "objective": Objective, "risk": Risk, "control_test": ControlTest,
    "sample": Sample, "issue": Issue, "action": Action,
}
HISTORY_MODELS = {**MODELS, "control": Control, "evidence": Evidence}
DELETED_KEYS = ("objective", "risk", "control_test", "sample", "issue", "action")


# Helpers ---------------------------------------------------------------------

def _require(user, roles):
    if user.role not in roles:
        raise PermissionDenied


def _in_my_organization(user, obj):
    """A record from another organization is 404, the same answer as a missing one."""
    if obj.organization_id != user.organization_id:
        raise Http404("Not found")


def _model_for(model_key):
    try:
        return MODELS[model_key]
    except KeyError:
        raise Http404("Not found") from None


def _history_model(model_key):
    try:
        return HISTORY_MODELS[model_key]
    except KeyError:
        raise Http404("Not found") from None


def _check_owner(user, owner):
    if owner is None:
        return
    if owner.organization_id != user.organization_id:
        raise InvalidInput("The owner must belong to this organization.")
    if not owner.is_active:
        raise InvalidInput("The owner must be an active user.")


def _check_version(obj, expected_version):
    try:
        expected = int(expected_version)
    except (TypeError, ValueError):
        raise InvalidInput("The form is missing its version. Reload the page and try again.")
    if expected != obj.version:
        raise Conflict("This record was changed by someone else. Reload the page and try again.")


def _message(error):
    if hasattr(error, "message_dict"):
        return "; ".join(f"{field}: {' '.join(msgs)}" for field, msgs in error.message_dict.items())
    return " ".join(error.messages)


def _short(value):
    """History text. A related record is stored as its id, never its text (no emails)."""
    if value is None:
        return ""
    if hasattr(value, "_meta"):
        value = value.pk
    text = str(value)
    return text if len(text) <= 200 else text[:197] + "..."


def _history(old, obj, changed):
    return {field: {"old": _short(old.get(field)), "new": _short(getattr(obj, field))}
            for field in changed}


def _validate_project_type_fields(fields):
    if "custom_fields" in fields:
        try:
            validate_definitions(fields["custom_fields"] or [])
        except ValidationError as error:
            raise InvalidInput(_message(error)) from error
    if "labels" in fields:
        labels = fields["labels"] or {}
        if not isinstance(labels, dict):
            raise InvalidInput('Labels must be an object, for example {"risk": "Hazard"}.')
        unknown = sorted(set(labels) - set(ProjectType.DEFAULT_LABELS))
        if unknown:
            raise InvalidInput(f"Unknown record type: {', '.join(unknown)}.")
        for key, value in labels.items():
            if not isinstance(value, str) or not value.strip() or len(value) > 60:
                raise InvalidInput(f"The label for {key} must be 1 to 60 characters.")


def _write(user, obj, verb, action, *, after=None, changes=None, extra=None):
    """Validate, save and record in one transaction. The model's rules run here."""
    try:
        with transaction.atomic():
            obj.full_clean(validate_constraints=False)
            obj.save()
            if after is not None:
                after(obj)
            details = dict(extra or {})
            if changes:
                details["changes"] = changes
            record(f"audit.{action}.{verb}", actor=user, organization=user.organization,
                   target=obj, **details)
    except ValidationError as error:
        raise InvalidInput(_message(error)) from error
    except IntegrityError as error:
        raise Conflict("A record with this code already exists.") from error
    except ValueError as error:
        raise InvalidInput(str(error)) from error
    return obj


def _create(user, obj, action, *, roles=WRITE_ROLES, after=None, custom_values=None):
    _require(user, roles)
    obj.organization = user.organization
    if custom_values is not None:
        obj.custom_values = custom_values
    return _write(user, obj, "created", action, after=after)


def _update(user, model, pk, *, expected_version, changes, editable, action,
            roles=WRITE_ROLES, custom_values=None, check=None, on_change=None, extra=None,
            before_save=None):
    with transaction.atomic():
        # Lookup first (404). The row is locked, so a concurrent edit waits here.
        obj = get_object_or_404(scoped_queryset(model, user).select_for_update(), pk=pk)
        _require(user, roles)                       # then the role (403)
        _check_version(obj, expected_version)       # then the version (409)
        unknown = set(changes) - set(editable)
        if unknown:
            raise InvalidInput(f"These fields cannot be changed: {', '.join(sorted(unknown))}.")
        if check is not None:
            check(user, obj, changes)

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
        if before_save is not None:
            before_save(obj, changed)
        after = (lambda saved: on_change(saved, changed)) if on_change else None
        return _write(user, obj, "updated", action, after=after,
                      changes=_history(old, obj, changed), extra=extra)


def _soft_delete(user, model, pk, *, expected_version, action, guard=None):
    with transaction.atomic():
        obj = get_object_or_404(scoped_queryset(model, user).select_for_update(), pk=pk)
        _require(user, DELETE_ROLES)
        _check_version(obj, expected_version)
        if guard is not None:
            guard(user, obj)
        obj.deleted_at = timezone.now()
        obj.save()
        record(f"audit.{action}.deleted", actor=user, organization=user.organization, target=obj)
    return obj


def _transition(user, model, pk, *, expected_version, roles, verb, action, check, apply,
                scope=None, after=None):
    """One status change, in the same order as every other write: lookup, role,
    version, data and state checks, then save and audit event in one transaction."""
    with transaction.atomic():
        base = scope(user) if scope is not None else scoped_queryset(model, user)
        obj = get_object_or_404(base.select_for_update(), pk=pk)
        _require(user, roles)
        _check_version(obj, expected_version)
        check(user, obj)
        changes = apply(user, obj)
        return _write(user, obj, verb, action, changes=changes, after=after)


# Objectives ------------------------------------------------------------------

def create_objective(user, *, project, code, title, description="", custom_values=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    return _create(user, Objective(project=project, code=code, title=title,
                                   description=description),
                   "objective", custom_values=custom_values)


def update_objective(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Objective, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["objective"], action="objective", custom_values=custom_values)


# Risks -----------------------------------------------------------------------

def create_risk(user, *, project, code, title, likelihood, impact, description="", owner=None,
                objective=None, controls=(), custom_values=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    _check_owner(user, owner)
    chosen = list(controls)
    risk = Risk(project=project, code=code, title=title, description=description,
                likelihood=likelihood, impact=impact, owner=owner, objective=objective)

    def attach(saved):
        saved.set_controls(chosen)   # also checks each control is in this organization

    return _create(user, risk, "risk", after=attach, custom_values=custom_values)


def update_risk(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Risk, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["risk"], action="risk", custom_values=custom_values,
                   check=lambda u, _obj, c: _check_owner(u, c.get("owner")) if "owner" in c else None)


# Control tests (the tester is always the signed-in user) ---------------------

def create_control_test(user, *, control, round, result=Result.NOT_TESTED,
                        notes="", performed_on=None):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, control)
    test = ControlTest(control=control, round=round, tester=user, result=result,
                       notes=notes, performed_on=performed_on)
    return _create(user, test, "control_test")


def _void_signoffs_on_edit(obj, changed):
    """An edit to the result, notes or date voids both sign-offs (architecture 8.3)."""
    if set(changed) & {"result", "notes", "performed_on"}:
        SignOff.void_for(obj)


def update_control_test(user, pk, *, expected_version, **changes):
    return _update(user, ControlTest, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["control_test"], action="control_test",
                   before_save=_void_signoffs_on_edit)


# Samples ---------------------------------------------------------------------

def create_sample(user, *, control_test, evidence, sample_ref, result=Result.NOT_TESTED, notes=""):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, control_test)
    _in_my_organization(user, evidence)
    sample = Sample(control_test=control_test, evidence=evidence, sample_ref=sample_ref,
                    result=result, notes=notes)
    return _create(user, sample, "sample")


def update_sample(user, pk, *, expected_version, **changes):
    return _update(user, Sample, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["sample"], action="sample")


# Issues ----------------------------------------------------------------------

def create_issue(user, *, project, title, severity, control=None, description="", owner=None,
                 due_date=None, custom_values=None, condition="", criteria="", cause="",
                 effect="", recommendation="", date_found=None):
    """A new issue is always a draft. Publishing it is a separate step."""
    _require(user, WRITE_ROLES)
    _in_my_organization(user, project)
    _check_owner(user, owner)
    issue = Issue(project=project, control=control, title=title, description=description,
                  severity=severity, owner=owner, due_date=due_date, condition=condition,
                  criteria=criteria, cause=cause, effect=effect,
                  recommendation=recommendation, date_found=date_found)
    return _create(user, issue, "issue", custom_values=custom_values)


def update_issue(user, pk, *, expected_version, custom_values=None, **changes):
    return _update(user, Issue, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["issue"], action="issue", custom_values=custom_values,
                   check=lambda u, _obj, c: _check_owner(u, c.get("owner")) if "owner" in c else None)


def publish_issue(user, pk, *, expected_version):
    def check(u, obj):
        if obj.status != Issue.Status.DRAFT:
            raise Conflict("Only a draft issue can be published.")
        missing = [label for field, label in PUBLISH_REQUIRED if not getattr(obj, field)]
        if missing:
            raise InvalidInput("Cannot publish yet. Missing: " + ", ".join(missing) + ".")
        _check_owner(u, obj.owner)

    def apply(u, obj):
        old = obj.status
        obj.status = Issue.Status.OPEN
        obj.published_by = u
        obj.published_at = timezone.now()
        return {"status": {"old": old, "new": obj.status}}

    return _transition(user, Issue, pk, expected_version=expected_version, roles=PUBLISH_ROLES,
                       verb="published", action="issue", check=check, apply=apply,
                       after=lambda saved: notify_issue_published(saved))


def close_issue(user, pk, *, expected_version):
    def check(u, obj):
        if obj.status != Issue.Status.OPEN:
            raise Conflict("Only a published issue can be closed.")
        still_open = (scoped_queryset(Action, u).filter(issue=obj)
                      .exclude(status=Action.Status.CLOSED).count())
        if still_open:
            raise Conflict(f"{still_open} action(s) on this issue are not closed yet.")

    def apply(u, obj):
        old = obj.status
        obj.status = Issue.Status.CLOSED
        obj.closed_by = u
        obj.closed_at = timezone.now()
        return {"status": {"old": old, "new": obj.status}}

    return _transition(user, Issue, pk, expected_version=expected_version, roles=WRITE_ROLES,
                       verb="closed", action="issue", check=check, apply=apply)


# Actions (under an issue; the owner is emailed after the commit) -------------

def create_action(user, *, issue, owner, title, due_date):
    _require(user, WRITE_ROLES)
    _in_my_organization(user, issue)
    _check_owner(user, owner)
    try:
        with transaction.atomic():
            action = assign_action(organization=user.organization, owner=owner,
                                   title=title, due_date=due_date, issue=issue)
            record("audit.action.created", actor=user, organization=user.organization,
                   target=action)
    except ValueError as error:
        raise InvalidInput(str(error)) from error
    return action


def _notify_new_owner(obj, changed):
    if "owner" in changed and obj.owner is not None:
        notify_assigned(obj)


def update_action(user, pk, *, expected_version, reason="", **changes):
    def check(u, obj, c):
        if "owner" in c:
            _check_owner(u, c["owner"])
        if ("due_date" in c and c["due_date"] != obj.due_date
                and obj.issue.status != Issue.Status.DRAFT and not (reason or "").strip()):
            raise InvalidInput("Changing the due date of an action on a published issue needs a reason.")

    extra = {"reason": reason.strip()} if (reason or "").strip() else None
    return _update(user, Action, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["action"], action="action", check=check,
                   on_change=_notify_new_owner, extra=extra)


def _action_scope(user):
    """A business user only reaches their own actions. Anyone else's is 404."""
    queryset = scoped_queryset(Action, user)
    if user.role == R.BUSINESS_USER:
        return queryset.filter(owner=user)
    return queryset


def submit_action(user, pk, *, expected_version, note):
    def check(_u, obj):
        if not (note or "").strip():
            raise InvalidInput("A submission note is required.")
        if obj.status != Action.Status.OPEN:
            raise Conflict("Only an open action can be submitted.")
        if obj.issue.status != Issue.Status.OPEN:
            raise Conflict("The issue must be published before its actions are submitted.")

    def apply(_u, obj):
        old = obj.status
        obj.status = Action.Status.SUBMITTED
        obj.submission_note = note.strip()
        obj.submitted_at = timezone.now()
        return {"status": {"old": old, "new": obj.status}}

    return _transition(user, Action, pk, expected_version=expected_version, roles=SUBMIT_ROLES,
                       verb="submitted", action="action", check=check, apply=apply,
                       scope=_action_scope)


def close_action(user, pk, *, expected_version):
    def check(_u, obj):
        if obj.status != Action.Status.SUBMITTED:
            raise Conflict("Only a submitted action can be closed.")

    def apply(u, obj):
        old = obj.status
        obj.status = Action.Status.CLOSED
        obj.closed_by = u
        obj.closed_at = timezone.now()
        return {"status": {"old": old, "new": obj.status}}

    return _transition(user, Action, pk, expected_version=expected_version, roles=WRITE_ROLES,
                       verb="closed", action="action", check=check, apply=apply)


def reject_action(user, pk, *, expected_version, comment):
    def check(_u, obj):
        if not (comment or "").strip():
            raise InvalidInput("A reason is needed to reject an action.")
        if obj.status != Action.Status.SUBMITTED:
            raise Conflict("Only a submitted action can be rejected.")

    def apply(_u, obj):
        old = obj.status
        obj.status = Action.Status.OPEN
        obj.auditor_comment = comment.strip()
        obj.submitted_at = None
        return {"status": {"old": old, "new": obj.status}}

    return _transition(user, Action, pk, expected_version=expected_version, roles=WRITE_ROLES,
                       verb="rejected", action="action", check=check, apply=apply)


def my_actions(user):
    """Actions assigned to this user on published or closed issues. Drafts never show."""
    return (scoped_queryset(Action, user)
            .filter(owner=user)
            .exclude(issue__status=Issue.Status.DRAFT)
            .select_related("issue")
            .order_by("due_date"))


# Project types (admin only; the service validates, the form only helps) ------

def create_project_type(user, **fields):
    _require(user, ADMIN_ROLES)
    unknown = set(fields) - set(EDITABLE["project_type"])
    if unknown:
        raise InvalidInput(f"These fields cannot be set: {', '.join(sorted(unknown))}.")
    _validate_project_type_fields(fields)
    return _create(user, ProjectType(**fields), "project_type", roles=ADMIN_ROLES)


def update_project_type(user, pk, *, expected_version, **changes):
    return _update(user, ProjectType, pk, expected_version=expected_version, changes=changes,
                   editable=EDITABLE["project_type"], action="project_type", roles=ADMIN_ROLES,
                   check=lambda _u, _obj, c: _validate_project_type_fields(c))


# Delete, restore, deleted list ------------------------------------------------

def _guard_objective(user, obj):
    if scoped_queryset(Risk, user).filter(objective=obj).exists():
        raise Conflict("This objective still has risks. Move or delete them first.")


def _guard_control_test(user, obj):
    if scoped_queryset(Sample, user).filter(control_test=obj).exists():
        raise Conflict("This control test still has samples. Delete the samples first.")


def _guard_issue(user, obj):
    if scoped_queryset(Action, user).filter(issue=obj).exists():
        raise Conflict("This issue still has actions. Delete the actions first.")


GUARDS = {
    "objective": _guard_objective,
    "control_test": _guard_control_test,
    "issue": _guard_issue,
}


def delete_record(user, *, model_key, pk, expected_version):
    model = _model_for(model_key)
    return _soft_delete(user, model, pk, expected_version=expected_version,
                        action=model_key, guard=GUARDS.get(model_key))


def restore_record(user, *, model_key, pk):
    model = _model_for(model_key)
    try:
        with transaction.atomic():
            obj = get_object_or_404(
                scoped_queryset(model, user, include_deleted=True).select_for_update(), pk=pk)
            if obj.deleted_at is None:
                raise InvalidInput("This record is not deleted.")
            restore_scoped(obj, user)   # admins only, own organization only
    except IntegrityError as error:
        raise Conflict("A live record with the same code exists, so this one cannot be restored.") from error
    return obj


def candidate_for_delete(user, *, model_key, pk):
    """The record a delete form would remove. Lookup first (404), then the role (403)."""
    model = _model_for(model_key)
    obj = get_object_or_404(scoped_queryset(model, user), pk=pk)
    _require(user, DELETE_ROLES)
    return obj


def list_deleted(user):
    """Soft-deleted records of the organization, newest first. Admins only."""
    _require(user, ADMIN_ROLES)
    rows = []
    for key in DELETED_KEYS:
        model = MODELS[key]
        for obj in scoped_queryset(model, user, include_deleted=True).filter(deleted_at__isnull=False):
            rows.append({"key": key, "label": model.__name__, "pk": obj.pk,
                         "name": record_name(obj), "deleted_at": obj.deleted_at})
    return sorted(rows, key=lambda row: row["deleted_at"], reverse=True)


def record_name(obj):
    for field in ("code", "title", "sample_ref", "round"):
        value = getattr(obj, field, "")
        if value:
            return str(value)
    return str(obj.pk)


# History (read only) ----------------------------------------------------------

def history_for(user, model_key, pk):
    """The record's audit events, oldest first, with the actor's email. Lookup first, then role."""
    model = _history_model(model_key)
    obj = get_object_or_404(scoped_queryset(model, user, include_deleted=True), pk=pk)
    _require(user, READ_ROLES)
    events = list(
        scoped_queryset(AuditEvent, user)
        .filter(target_type=model.__name__, target_id=str(obj.pk))
        .order_by("occurred_at")
    )
    actor_ids = {e.actor_id for e in events if e.actor_id}
    emails = dict(scoped_queryset(User, user).filter(pk__in=list(actor_ids))
                  .values_list("pk", "email"))
    rows = []
    for event in events:
        changes = (event.details or {}).get("changes", {})
        rows.append({
            "when": event.occurred_at,
            "action": event.action,
            "who": emails.get(event.actor_id, "system"),
            "changes": [(field, c.get("old", ""), c.get("new", "")) for field, c in changes.items()],
        })
    return model.__name__, rows
