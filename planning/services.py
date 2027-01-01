"""Planning use cases: risk scores, mitigations, the matrix, test attributes.

Every public function: lookup first (404 for a project the user cannot see), then
role and project right (403), then data (400) and state (409). Every write records
an audit event in the same transaction.
"""
import uuid

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit.models import Control, Risk
from core.audit import record
from core.models import User
from core.scoping import can_act_on_project, scoped_queryset, visible_projects
from core.services.errors import Conflict, InvalidInput
from planning.models import MAX_ATTRIBUTES, ControlAttribute, Mitigation, RiskScore

R = User.Role
PLAN_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})
TEXT_MAX = 200


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise Http404("Not found") from None


def _visible_project(user, project_pk):
    return get_object_or_404(visible_projects(user), pk=_uuid(project_pk))


def _may_plan(user, project):
    if user.role not in PLAN_ROLES or not can_act_on_project(user, project, "edit_audit_records"):
        raise PermissionDenied


def _scale(value, label):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise InvalidInput(f"{label} must be a whole number from 1 to 5.") from None
    if not 1 <= number <= 5:
        raise InvalidInput(f"{label} must be from 1 to 5.")
    return number


def _risk_in_view(user, risk_pk):
    visible = visible_projects(user)
    return get_object_or_404(scoped_queryset(Risk, user).filter(project__in=visible),
                             pk=_uuid(risk_pk))


def set_risk_score(user, *, risk_pk, likelihood, impact):
    """Set or change a risk's likelihood and impact. Re-scoring updates the same row."""
    likelihood = _scale(likelihood, "Likelihood")
    impact = _scale(impact, "Impact")
    risk = _risk_in_view(user, risk_pk)
    _may_plan(user, risk.project)
    try:
        with transaction.atomic():
            score = scoped_queryset(RiskScore, user).select_for_update().filter(risk=risk).first()
            if score is None:
                score = RiskScore(organization=user.organization, risk=risk,
                                  likelihood=likelihood, impact=impact)
                old_l, old_i = "", ""
            else:
                if (score.likelihood, score.impact) == (likelihood, impact):
                    return score
                old_l, old_i = str(score.likelihood), str(score.impact)
                score.likelihood, score.impact = likelihood, impact
            score.save()
            record("planning.risk_score.set", actor=user, organization=user.organization,
                   target=score, rating=score.rating,
                   changes={"likelihood": {"old": old_l, "new": str(likelihood)},
                            "impact": {"old": old_i, "new": str(impact)}})
    except IntegrityError as error:
        raise Conflict("This risk was scored at the same time. Reload and try again.") from error
    return score


def link_mitigation(user, *, risk_pk, control_pk):
    risk = _risk_in_view(user, risk_pk)
    _may_plan(user, risk.project)
    control = get_object_or_404(scoped_queryset(Control, user).filter(project=risk.project),
                                pk=_uuid(control_pk))
    try:
        with transaction.atomic():
            link = Mitigation(organization=user.organization, risk=risk, control=control)
            link.save()
            record("planning.mitigation.linked", actor=user, organization=user.organization,
                   target=link, risk=risk.code, control=control.code)
    except IntegrityError as error:
        raise Conflict("This risk is already linked to this control.") from error
    return link


def unlink_mitigation(user, *, mitigation_pk):
    visible = visible_projects(user)
    link = get_object_or_404(scoped_queryset(Mitigation, user).filter(risk__project__in=visible),
                             pk=_uuid(mitigation_pk))
    _may_plan(user, link.risk.project)
    with transaction.atomic():
        link.deleted_at = timezone.now()
        link.save()
        record("planning.mitigation.unlinked", actor=user, organization=user.organization,
               target=link)
    return link


def matrix(user, *, project_pk):
    """Risks with their score and links, and controls that mitigate no risk."""
    project = _visible_project(user, project_pk)
    if not can_act_on_project(user, project, "view_project"):
        raise PermissionDenied
    risks = list(scoped_queryset(Risk, user).filter(project=project).order_by("code"))
    scores = {s.risk_id: s for s in scoped_queryset(RiskScore, user).filter(risk__project=project)}
    links = list(scoped_queryset(Mitigation, user).filter(risk__project=project)
                 .select_related("control"))
    controls = list(scoped_queryset(Control, user).filter(project=project).order_by("code"))
    rows = []
    for risk in risks:
        linked = [link.control for link in links if link.risk_id == risk.pk]
        score = scores.get(risk.pk)
        rows.append({
            "risk": risk,
            "score": score.score if score else None,
            "rating": score.rating if score else None,
            "controls": linked,
            "not_covered": not linked,
        })
    linked_control_ids = {link.control_id for link in links}
    return {
        "rows": rows,
        "controls": controls,
        "controls_without_risk": [c for c in controls if c.pk not in linked_control_ids],
    }


def add_control_attribute(user, *, control_pk, position, text):
    visible = visible_projects(user)
    control = get_object_or_404(scoped_queryset(Control, user).filter(project__in=visible),
                                pk=_uuid(control_pk))
    _may_plan(user, control.project)
    try:
        position = int(position)
    except (TypeError, ValueError):
        raise InvalidInput("The position must be a whole number.") from None
    if not 1 <= position <= MAX_ATTRIBUTES:
        raise InvalidInput(f"The position must be from 1 to {MAX_ATTRIBUTES}.")
    text = (text or "").strip()
    if not text or len(text) > TEXT_MAX:
        raise InvalidInput(f"An attribute is 1 to {TEXT_MAX} characters.")
    if scoped_queryset(ControlAttribute, user).filter(control=control).count() >= MAX_ATTRIBUTES:
        raise Conflict(f"A control has at most {MAX_ATTRIBUTES} test attributes.")
    try:
        with transaction.atomic():
            attribute = ControlAttribute(organization=user.organization, control=control,
                                         position=position, text=text)
            attribute.save()
            record("planning.attribute.added", actor=user, organization=user.organization,
                   target=attribute, position=position)
    except IntegrityError as error:
        raise Conflict(f"Position {position} is already used on this control.") from error
    return attribute
