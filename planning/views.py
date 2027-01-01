"""Planning pages. Thin: the project is looked up through visibility (404); the rules
live in planning.services."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.services.errors import Conflict, InvalidInput
from planning import services


def _notice(request, message, back, status):
    return render(request, "audit/notice.html", {"message": message, "back": back}, status=status)


def _run(request, back, action):
    try:
        action()
    except (InvalidInput, Conflict) as error:
        return _notice(request, str(error), back, 409 if isinstance(error, Conflict) else 400)
    return redirect(back)


@login_required
def matrix(request, project_pk):
    data = services.matrix(request.user, project_pk=project_pk)
    return render(request, "planning/matrix.html", {
        **data, "project_pk": project_pk, "back": reverse("controls:list"),
    })


@login_required
@require_POST
def score_risk(request, project_pk, risk_pk):
    back = reverse("planning:matrix", args=[project_pk])
    return _run(request, back, lambda: services.set_risk_score(
        request.user, risk_pk=risk_pk,
        likelihood=request.POST.get("likelihood"), impact=request.POST.get("impact")))


@login_required
@require_POST
def link(request, project_pk, risk_pk):
    back = reverse("planning:matrix", args=[project_pk])
    return _run(request, back, lambda: services.link_mitigation(
        request.user, risk_pk=risk_pk, control_pk=request.POST.get("control")))


@login_required
@require_POST
def unlink(request, project_pk, mitigation_pk):
    back = reverse("planning:matrix", args=[project_pk])
    return _run(request, back, lambda: services.unlink_mitigation(
        request.user, mitigation_pk=mitigation_pk))
