"""Control pages. Thin: login and role at the edge, the work in controls.services."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from controls import services
from controls.forms import ControlForm
from core.permissions import require_role, role_required
from core.services.errors import Conflict, InvalidInput


@login_required
def control_list(request):
    return render(request, "controls/list.html", {
        "controls": services.list_controls(request.user),
        "can_write": request.user.role in services.WRITE_CONTROLS,
    })


@login_required
def control_detail(request, pk):
    control = services.get_control(request.user, pk)
    return render(request, "controls/detail.html", {
        "control": control,
        "can_write": request.user.role in services.WRITE_CONTROLS,
    })


@role_required(*services.WRITE_CONTROLS)
def control_create(request):
    form = ControlForm(request.POST or None, organization=request.user.organization)
    if request.method == "POST" and form.is_valid():
        try:
            control = services.create_control(
                request.user,
                project=form.cleaned_data["project"],
                code=form.cleaned_data["code"],
                title=form.cleaned_data["title"],
                owner=form.cleaned_data["owner"],
            )
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect("controls:detail", pk=control.pk)
    return render(request, "controls/form.html", {
        "form": form, "title": "New control", "back": reverse("controls:list"),
    })


@login_required
def control_edit(request, pk):
    control = services.get_control(request.user, pk)  # 404 before the role check
    require_role(request.user, services.WRITE_CONTROLS)
    form = ControlForm(
        request.POST or None, instance=control, organization=request.user.organization,
        editing=True, initial={"expected_version": str(control.version)},
    )
    if request.method == "POST" and form.is_valid():
        try:
            services.update_control(
                request.user, pk,
                expected_version=form.cleaned_data["expected_version"],
                code=form.cleaned_data["code"],
                title=form.cleaned_data["title"],
                owner=form.cleaned_data["owner"],
            )
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect("controls:detail", pk=pk)
    return render(request, "controls/form.html", {
        "form": form, "title": f"Edit {control.code}",
        "back": reverse("controls:detail", args=[pk]),
    })
