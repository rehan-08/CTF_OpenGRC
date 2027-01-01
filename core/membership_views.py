"""Project members page (T4). Visibility and the rules live in core.scoping and
core.membership_services. These views read the form and redirect."""
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core import membership_services as services
from core.models import ProjectMember, User
from core.scoping import can_act_on_project, scoped_queryset, visible_projects
from core.services.errors import Conflict, InvalidInput


def _notice(request, message, back, status):
    return render(request, "audit/notice.html", {"message": message, "back": back}, status=status)


@login_required
def members(request, project_pk):
    project = get_object_or_404(visible_projects(request.user), pk=project_pk)
    rows = (scoped_queryset(ProjectMember, request.user).filter(project=project)
            .select_related("user").order_by("user__email"))
    taken = [row.user_id for row in rows]
    candidates = (scoped_queryset(User, request.user).filter(is_active=True)
                  .exclude(pk__in=taken).order_by("email"))
    return render(request, "core/members.html", {
        "project": project, "rows": rows, "candidates": candidates,
        "roles": ProjectMember.Role.choices,
        "can_manage": can_act_on_project(request.user, project, "manage_members"),
        "back": reverse("controls:list"),
    })


@login_required
@require_POST
def member_add(request, project_pk):
    back = reverse("project_members", args=[project_pk])
    try:
        person_pk = int(request.POST.get("user", ""))
    except ValueError:
        raise Http404("Not found")
    person = get_object_or_404(scoped_queryset(User, request.user), pk=person_pk)
    try:
        services.add_member(request.user, project_pk=project_pk, member=person,
                            role=request.POST.get("role", ""))
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return _notice(request, str(error), back, status)
    return redirect(back)


@login_required
@require_POST
def member_remove(request, project_pk, membership_pk):
    back = reverse("project_members", args=[project_pk])
    try:
        services.remove_member(request.user, project_pk=project_pk, membership_pk=membership_pk)
    except Conflict as error:
        return _notice(request, str(error), back, 409)
    return redirect(back)
