"""Control-test use cases: plans, sample sizes, sign-offs, review notes, issues from failed tests.

Every write: lookup (404 across organizations), role (403), version (409), data and
state checks (400, 409), then save and audit event in one transaction.
core/tests/test_service_rules.py checks that every write records an audit event.
"""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit.models import ControlTest, Issue, Result, Sample
from audit.services import READ_ROLES, WRITE_ROLES, _check_version, _require, _write
from core.models import User
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput
from testing.models import DEFAULT_SAMPLE_SIZES, ReviewNote, SignOff, TestPlan

R = User.Role
REVIEW_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER})  # architecture 8.2
PREPARER = SignOff.Role.PREPARER
REVIEWER = SignOff.Role.REVIEWER
NOTE_MAX = 2000


def _lookup_test(user, pk):
    """The control test, locked for the rest of the transaction. Another organization is 404."""
    return get_object_or_404(scoped_queryset(ControlTest, user).select_for_update(), pk=pk)


def _signoff(user, test, role):
    return scoped_queryset(SignOff, user).filter(control_test=test, role=role).first()


def _whole_number(value, message):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise InvalidInput(message) from None


def check_can_write(user, control_test_pk):
    """Before showing a form: lookup first (404), then the write role (403). No lock, no write."""
    get_object_or_404(scoped_queryset(ControlTest, user), pk=control_test_pk)
    _require(user, WRITE_ROLES)


# Plans and sample sizes ------------------------------------------------------

def plan_test(user, control_test_pk, *, frequency, sample_size=None, reason=""):
    """Plan a test. Its frequency sets the default sample size (architecture section 9)."""
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, WRITE_ROLES)
        if frequency not in DEFAULT_SAMPLE_SIZES:
            raise InvalidInput("Choose a frequency.")
        default = DEFAULT_SAMPLE_SIZES[frequency]
        if sample_size in (None, ""):
            size = default
        else:
            size = _whole_number(sample_size, "The sample size must be a whole number.")
        if size < 1:
            raise InvalidInput("The sample size must be at least 1.")
        reason = (reason or "").strip()
        if size != default and not reason:
            raise InvalidInput("A written reason is needed to change the default sample size.")
        if scoped_queryset(TestPlan, user).filter(control_test=test).exists():
            raise Conflict("This test is already planned. Change its sample size instead.")
        plan = TestPlan(control_test=test, frequency=frequency, sample_size=size, reason=reason)
        plan.organization = user.organization
        return _write(user, plan, "created", "test_plan")


def change_sample_size(user, control_test_pk, *, expected_version, sample_size, reason):
    """Change a planned sample size. A written reason is always required."""
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, WRITE_ROLES)
        plan = scoped_queryset(TestPlan, user).select_for_update().filter(control_test=test).first()
        if plan is None:
            raise Conflict("Plan this test before changing its sample size.")
        _check_version(plan, expected_version)
        reason = (reason or "").strip()
        if not reason:
            raise InvalidInput("A written reason is needed to change the sample size.")
        size = _whole_number(sample_size, "The sample size must be a whole number.")
        if size < 1:
            raise InvalidInput("The sample size must be at least 1.")
        if size == plan.sample_size:
            raise Conflict("The sample size is already that value.")
        old = plan.sample_size
        plan.sample_size = size
        plan.reason = reason
        return _write(user, plan, "updated", "test_plan",
                      changes={"sample_size": {"old": str(old), "new": str(size)}},
                      extra={"reason": reason})


# Sign-offs -------------------------------------------------------------------

def sign_off_preparer(user, control_test_pk, *, expected_version):
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, WRITE_ROLES)
        _check_version(test, expected_version)
        if test.result == Result.NOT_TESTED:
            raise Conflict("Record a result before signing as preparer.")
        if _signoff(user, test, PREPARER) is not None:
            raise Conflict("This test is already signed as prepared.")
        signoff = SignOff(control_test=test, role=PREPARER, user=user)
        signoff.organization = user.organization
        return _write(user, signoff, "created", "signoff", extra={"role": PREPARER, "test": str(test.pk)})


def sign_off_reviewer(user, control_test_pk, *, expected_version):
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, REVIEW_ROLES)
        _check_version(test, expected_version)
        prepared = _signoff(user, test, PREPARER)
        if prepared is None:
            raise Conflict("The preparer must sign before the reviewer.")
        if prepared.user_id == user.pk:
            raise PermissionDenied  # nobody reviews their own preparer work (R7)
        if _signoff(user, test, REVIEWER) is not None:
            raise Conflict("This test is already signed as reviewed.")
        open_notes = scoped_queryset(ReviewNote, user).filter(
            control_test=test, status=ReviewNote.Status.OPEN).count()
        if open_notes:
            raise Conflict(f"{open_notes} review note(s) are still open.")
        signoff = SignOff(control_test=test, role=REVIEWER, user=user)
        signoff.organization = user.organization
        return _write(user, signoff, "created", "signoff", extra={"role": REVIEWER, "test": str(test.pk)})


# Review notes ----------------------------------------------------------------

def add_review_note(user, control_test_pk, *, expected_version, text):
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, WRITE_ROLES)
        _check_version(test, expected_version)
        text = (text or "").strip()
        if not text:
            raise InvalidInput("A review note cannot be empty.")
        if len(text) > NOTE_MAX:
            raise InvalidInput(f"A review note is at most {NOTE_MAX} characters.")
        note = ReviewNote(control_test=test, text=text, author=user, status=ReviewNote.Status.OPEN)
        note.organization = user.organization
        return _write(user, note, "created", "review_note", extra={"test": str(test.pk)})


def close_review_note(user, note_pk, *, expected_version):
    with transaction.atomic():
        note = get_object_or_404(scoped_queryset(ReviewNote, user).select_for_update(), pk=note_pk)
        _require(user, REVIEW_ROLES)
        _check_version(note, expected_version)
        if note.status == ReviewNote.Status.CLEARED:
            raise Conflict("This note is already cleared.")
        note.status = ReviewNote.Status.CLEARED
        note.cleared_by = user
        note.cleared_at = timezone.now()
        return _write(user, note, "updated", "review_note",
                      changes={"status": {"old": "OPEN", "new": "CLEARED"}})


# Issues from failed tests ----------------------------------------------------

def create_issue_from_test(user, control_test_pk, *, title, severity, description="",
                           owner=None, due_date=None):
    with transaction.atomic():
        test = _lookup_test(user, control_test_pk)
        _require(user, WRITE_ROLES)
        if test.result != Result.FAIL:
            raise Conflict("An issue can be raised only from a test that failed.")
        if owner is not None and (owner.organization_id != user.organization_id or not owner.is_active):
            raise InvalidInput("The owner must be an active user in this organization.")
        issue = Issue(
            project=test.control.project, control=test.control, control_test=test,
            title=(title or "").strip(), description=description or "",
            condition=f"{test.control.code} failed {test.round}.",
            severity=severity, owner=owner, due_date=due_date,
            date_found=timezone.localdate(), status=Issue.Status.DRAFT,
        )
        issue.organization = user.organization
        return _write(user, issue, "created", "issue", extra={"from_test": str(test.pk)})


# Reads -----------------------------------------------------------------------

def sample_progress(user, control_test_pk):
    test = get_object_or_404(scoped_queryset(ControlTest, user), pk=control_test_pk)
    _require(user, READ_ROLES)
    samples = scoped_queryset(Sample, user).filter(control_test=test).select_related("evidence")
    plan = scoped_queryset(TestPlan, user).filter(control_test=test).first()
    recorded = samples.count()
    planned = plan.sample_size if plan else None
    return {
        "test": test, "plan": plan, "samples": list(samples), "recorded": recorded,
        "passed": samples.filter(result=Result.PASS).count(),
        "exceptions": samples.filter(result=Result.FAIL).count(),
        "planned": planned,
        "remaining": max(planned - recorded, 0) if planned is not None else None,
    }


def workspace(user, control_test_pk):
    data = sample_progress(user, control_test_pk)
    test = data["test"]
    data["preparer"] = _signoff(user, test, PREPARER)
    data["reviewer"] = _signoff(user, test, REVIEWER)
    data["notes"] = list(scoped_queryset(ReviewNote, user).filter(control_test=test))
    data["open_notes"] = sum(1 for note in data["notes"] if note.status == ReviewNote.Status.OPEN)
    return data


def my_work(user):
    """Tests this user should act on next. Finished tests are left out."""
    _require(user, READ_ROLES)
    rows = []
    tests = scoped_queryset(ControlTest, user).select_related("control").order_by("control__code")
    for test in tests:
        open_notes = scoped_queryset(ReviewNote, user).filter(
            control_test=test, status=ReviewNote.Status.OPEN).count()
        preparer = _signoff(user, test, PREPARER)
        reviewer = _signoff(user, test, REVIEWER)
        if test.result == Result.NOT_TESTED:
            step = "Record the result"
        elif preparer is None:
            step = "Sign as preparer"
        elif open_notes:
            step = "Clear review notes"
        elif reviewer is None:
            step = "Sign as reviewer" if user.role in REVIEW_ROLES else "Waiting for reviewer"
        else:
            continue
        rows.append({"test": test, "step": step, "open_notes": open_notes})
    return rows


def record_attribute_result(user, *, sample_pk, attribute_pk, result, note=""):
    """Record one attribute's result on a sample. Voids both sign-offs (architecture 8.3)."""
    from audit.models import Sample
    from core.audit import record
    from core.scoping import can_act_on_project, visible_projects
    from planning.models import ControlAttribute
    from testing.models import SampleAttributeResult

    if result not in SampleAttributeResult.Result.values:
        raise InvalidInput("Choose Pass, Exception or Not applicable.")
    note = (note or "").strip()
    if result != SampleAttributeResult.Result.PASS and not note:
        raise InvalidInput("An exception or a not-applicable result needs a note.")
    if len(note) > NOTE_MAX:
        raise InvalidInput(f"A note is at most {NOTE_MAX} characters.")
    with transaction.atomic():
        visible = visible_projects(user)
        sample = get_object_or_404(
            scoped_queryset(Sample, user).select_for_update()
            .filter(control_test__control__project__in=visible), pk=sample_pk)
        control = sample.control_test.control
        if user.role not in WRITE_ROLES or not can_act_on_project(user, control.project, "test_and_sign_prep"):
            raise PermissionDenied
        attribute = get_object_or_404(
            scoped_queryset(ControlAttribute, user).filter(control=control), pk=attribute_pk)
        current = (scoped_queryset(SampleAttributeResult, user).select_for_update()
                   .filter(sample=sample, attribute=attribute).first())
        if current is None:
            current = SampleAttributeResult(organization=user.organization, sample=sample,
                                            attribute=attribute, recorded_by=user)
            old = ""
        else:
            old = current.result
        current.result = result
        current.note = note
        current.recorded_by = user
        current.save()
        SignOff.void_for(sample.control_test)
        record("testing.attribute_result.recorded", actor=user, organization=user.organization,
               target=current, changes={"result": {"old": old, "new": result}})
    return current


def sample_overall(user, *, sample_pk):
    from audit.models import Sample
    from core.scoping import visible_projects
    from testing.models import SampleAttributeResult, overall_result

    sample = get_object_or_404(
        scoped_queryset(Sample, user).filter(control_test__control__project__in=visible_projects(user)),
        pk=sample_pk)
    from planning.models import ControlAttribute
    expected = scoped_queryset(ControlAttribute, user).filter(control=sample.control_test.control).count()
    return overall_result(list(scoped_queryset(SampleAttributeResult, user).filter(sample=sample)), expected)
