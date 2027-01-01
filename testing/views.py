"""Control-test pages. Thin: login at the edge. The service does the lookup (404),
the role (403), the version (409) and the rules. Errors become a notice page."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied  # noqa: F401  (raised by services, shown as 403)
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.services.errors import Conflict, InvalidInput
from testing import services
from testing.forms import IssueFromTestForm, PlanForm


def _notice(request, message, back, status):
    return render(request, "audit/notice.html", {"message": message, "back": back}, status=status)


def _run(request, back, action):
    try:
        action()
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return _notice(request, str(error), back, status)
    return redirect(back)


@login_required
def my_work(request):
    return render(request, "testing/my_work.html", {"rows": services.my_work(request.user)})


@login_required
def workspace(request, pk):
    data = services.workspace(request.user, pk)
    return render(request, "testing/workspace.html", {
        **data,
        "back": reverse("testing:my_work"),
        "can_write": request.user.role in services.WRITE_ROLES,
        "can_review": request.user.role in services.REVIEW_ROLES,
    })


@login_required
def plan(request, pk):
    back = reverse("testing:workspace", args=[pk])
    services.check_can_write(request.user, pk)  # lookup (404), then role (403), before the form
    if request.method == "POST":
        form = PlanForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            return _run(request, back, lambda: services.plan_test(
                request.user, pk, frequency=data["frequency"],
                sample_size=data["sample_size"], reason=data["reason"] or ""))
    else:
        form = PlanForm()
    return render(request, "audit/form.html", {"form": form, "title": "Plan this test", "back": back})


@login_required
@require_POST
def plan_resize(request, pk):
    back = reverse("testing:workspace", args=[pk])
    return _run(request, back, lambda: services.change_sample_size(
        request.user, pk, expected_version=request.POST.get("expected_version", ""),
        sample_size=request.POST.get("sample_size", ""), reason=request.POST.get("reason", "")))


@login_required
@require_POST
def sign_preparer(request, pk):
    back = reverse("testing:workspace", args=[pk])
    return _run(request, back, lambda: services.sign_off_preparer(
        request.user, pk, expected_version=request.POST.get("expected_version", "")))


@login_required
@require_POST
def sign_reviewer(request, pk):
    back = reverse("testing:workspace", args=[pk])
    return _run(request, back, lambda: services.sign_off_reviewer(
        request.user, pk, expected_version=request.POST.get("expected_version", "")))


@login_required
@require_POST
def note_add(request, pk):
    back = reverse("testing:workspace", args=[pk])
    return _run(request, back, lambda: services.add_review_note(
        request.user, pk, expected_version=request.POST.get("expected_version", ""),
        text=request.POST.get("text", "")))


@login_required
@require_POST
def note_close(request, note_pk):
    back = reverse("testing:my_work")
    return _run(request, back, lambda: services.close_review_note(
        request.user, note_pk, expected_version=request.POST.get("expected_version", "")))


@login_required
def issue_from_test(request, pk):
    back = reverse("testing:workspace", args=[pk])
    services.check_can_write(request.user, pk)
    if request.method == "POST":
        form = IssueFromTestForm(request.POST, organization=request.user.organization)
        if form.is_valid():
            data = form.cleaned_data
            return _run(request, back, lambda: services.create_issue_from_test(
                request.user, pk, title=data["title"], severity=data["severity"],
                description=data["description"] or "", owner=data["owner"],
                due_date=data["due_date"]))
    else:
        form = IssueFromTestForm(organization=request.user.organization)
    return render(request, "audit/form.html", {
        "form": form, "title": "Raise an issue from this test", "back": back,
    })
