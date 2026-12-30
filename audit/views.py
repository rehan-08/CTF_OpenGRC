"""Audit pages (KAN-59). Role checks run on the server. A record from another
organization is 404 before any role is checked (R4)."""
import csv
import io

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from audit.forms import (ActionForm, ControlTestForm, CustomFieldMixin, IssueForm,
                         ObjectiveForm, ProjectTypeForm, RiskForm, SampleForm)
from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.audit import record
from core.custom_fields import definitions_for
from core.models import ProjectType, User
from core.permissions import CAN_MANAGE_USERS, CAN_VIEW_ALL_CONTROLS, require_role, role_required
from core.scoping import get_scoped_or_404, scoped_queryset
from notifications.services import assign_action

R = User.Role
READ_ROLES = CAN_VIEW_ALL_CONTROLS
WRITE_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _list(request, *, title, headers, objects, cells, detail_name, create_name=None):
    rows = [(reverse(detail_name, args=[o.pk]), cells(o)) for o in objects]
    return render(request, "audit/list.html", {
        "title": title, "headers": headers, "rows": rows,
        "create_url": reverse(create_name) if create_name else None,
        "can_write": request.user.role in WRITE_ROLES,
    })


def _detail(request, model, pk, *, title, list_url, fields):
    obj = get_scoped_or_404(model, request.user, pk=pk)
    require_role(request.user, READ_ROLES)
    return render(request, "audit/detail.html", {
        "title": title, "back": list_url, "fields": fields(obj),
    })


def _custom_rows(obj, project_type, entity):
    return [(d["label"], obj.custom_values.get(d["key"], ""))
            for d in definitions_for(project_type, entity)]


def _create(request, form_class, *, title, list_url, action, extra=None):
    org = request.user.organization
    kwargs = {"organization": org}
    if issubclass(form_class, CustomFieldMixin):
        kwargs["project_id"] = request.POST.get("project") or request.GET.get("project")
    form = form_class(request.POST or None, **kwargs)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.organization = org
        for field, value in (extra or {}).items():
            setattr(obj, field, value)
        try:
            with transaction.atomic():
                obj.save()
                form.save_m2m()
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "A record with this code already exists in this project.")
        except ValueError:
            form.add_error(None, "That choice is not allowed for this organization.")
        else:
            record(f"audit.{action}.created", actor=request.user, organization=org, target=obj)
            return redirect(list_url)
    return render(request, "audit/form.html", {"form": form, "title": title, "back": list_url})


def _cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


# Objectives

@role_required(*READ_ROLES)
def objective_list(request):
    objectives = scoped_queryset(Objective, request.user).select_related("project")
    return _list(request, title="Objectives", headers=["Code", "Title", "Project"],
                 objects=objectives,
                 cells=lambda o: [o.code, o.title, o.project.name],
                 detail_name="audit:objective_detail", create_name="audit:objective_create")


@role_required(*WRITE_ROLES)
def objective_create(request):
    return _create(request, ObjectiveForm, title="New objective",
                   list_url=reverse("audit:objective_list"), action="objective")


@login_required
def objective_detail(request, pk):
    return _detail(request, Objective, pk, title="Objective",
                   list_url=reverse("audit:objective_list"),
                   fields=lambda o: [("Code", o.code), ("Title", o.title),
                                     ("Description", o.description), ("Project", o.project.name)])


# Risks

@role_required(*READ_ROLES)
def risk_list(request):
    risks = scoped_queryset(Risk, request.user).select_related("owner")
    return _list(request, title="Risks",
                 headers=["Code", "Title", "Likelihood", "Impact", "Owner"], objects=risks,
                 cells=lambda r: [r.code, r.title, r.likelihood, r.impact,
                                  r.owner.email if r.owner else "unassigned"],
                 detail_name="audit:risk_detail", create_name="audit:risk_create")


@role_required(*WRITE_ROLES)
def risk_create(request):
    return _create(request, RiskForm, title="New risk",
                   list_url=reverse("audit:risk_list"), action="risk")


@login_required
def risk_detail(request, pk):
    return _detail(request, Risk, pk, title="Risk", list_url=reverse("audit:risk_list"),
                   fields=lambda r: [
                       ("Code", r.code), ("Title", r.title), ("Description", r.description),
                       ("Project", r.project.name), ("Likelihood", r.likelihood),
                       ("Impact", r.impact), ("Owner", r.owner.email if r.owner else ""),
                       ("Linked controls", ", ".join(c.code for c in r.controls.all())),
                   ] + _custom_rows(r, r.project.project_type, "risk"))


# Control tests

@role_required(*READ_ROLES)
def control_test_list(request):
    tests = scoped_queryset(ControlTest, request.user).select_related("control", "tester")
    return _list(request, title="Control tests",
                 headers=["Control", "Round", "Result", "Tester", "Performed on"], objects=tests,
                 cells=lambda t: [t.control.code, t.round, t.get_result_display(),
                                  t.tester.email, t.performed_on or "-"],
                 detail_name="audit:control_test_detail",
                 create_name="audit:control_test_create")


@role_required(*WRITE_ROLES)
def control_test_create(request):
    return _create(request, ControlTestForm, title="New control test",
                   list_url=reverse("audit:control_test_list"), action="control_test",
                   extra={"tester": request.user})


@login_required
def control_test_detail(request, pk):
    return _detail(request, ControlTest, pk, title="Control test",
                   list_url=reverse("audit:control_test_list"),
                   fields=lambda t: [
                       ("Control", f"{t.control.code} {t.control.title}"), ("Round", t.round),
                       ("Result", t.get_result_display()), ("Tester", t.tester.email),
                       ("Performed on", t.performed_on), ("Notes", t.notes),
                   ])


# Samples

@role_required(*READ_ROLES)
def sample_list(request):
    samples = scoped_queryset(Sample, request.user).select_related("control_test__control")
    return _list(request, title="Samples", headers=["Reference", "Control", "Result"],
                 objects=samples,
                 cells=lambda s: [s.sample_ref, s.control_test.control.code,
                                  s.get_result_display()],
                 detail_name="audit:sample_detail", create_name="audit:sample_create")


@role_required(*WRITE_ROLES)
def sample_create(request):
    return _create(request, SampleForm, title="New sample",
                   list_url=reverse("audit:sample_list"), action="sample")


@login_required
def sample_detail(request, pk):
    return _detail(request, Sample, pk, title="Sample", list_url=reverse("audit:sample_list"),
                   fields=lambda s: [
                       ("Reference", s.sample_ref),
                       ("Control test", str(s.control_test)),
                       ("Evidence", s.evidence.original_filename),
                       ("Result", s.get_result_display()), ("Notes", s.notes),
                   ])


# Issues

@role_required(*READ_ROLES)
def issue_list(request):
    issues = scoped_queryset(Issue, request.user).select_related("owner")
    return _list(request, title="Issues",
                 headers=["Title", "Severity", "Status", "Owner", "Due"], objects=issues,
                 cells=lambda i: [i.title, i.severity, i.get_status_display(),
                                  i.owner.email if i.owner else "unassigned",
                                  i.due_date or "-"],
                 detail_name="audit:issue_detail", create_name="audit:issue_create")


@role_required(*WRITE_ROLES)
def issue_create(request):
    return _create(request, IssueForm, title="New issue",
                   list_url=reverse("audit:issue_list"), action="issue")


@login_required
def issue_detail(request, pk):
    return _detail(request, Issue, pk, title="Issue", list_url=reverse("audit:issue_list"),
                   fields=lambda i: [
                       ("Title", i.title), ("Description", i.description),
                       ("Project", i.project.name),
                       ("Control", i.control.code if i.control else ""),
                       ("Severity", i.severity), ("Status", i.get_status_display()),
                       ("Owner", i.owner.email if i.owner else ""), ("Due", i.due_date),
                   ] + _custom_rows(i, i.project.project_type, "issue"))


# Actions (belong to an issue; the owner is emailed through the worker)

@role_required(*READ_ROLES)
def action_list(request):
    actions = scoped_queryset(Action, request.user).select_related("owner", "issue")
    return _list(request, title="Actions",
                 headers=["Title", "Issue", "Owner", "Due", "Status"], objects=actions,
                 cells=lambda a: [a.title, a.issue.title, a.owner.email,
                                  a.due_date, a.get_status_display()],
                 detail_name="audit:action_detail", create_name="audit:action_create")


@role_required(*WRITE_ROLES)
def action_create(request):
    org = request.user.organization
    form = ActionForm(request.POST or None, organization=org)
    if request.method == "POST" and form.is_valid():
        try:
            action = assign_action(
                organization=org, owner=form.cleaned_data["owner"],
                title=form.cleaned_data["title"], due_date=form.cleaned_data["due_date"],
                issue=form.cleaned_data["issue"],
            )
        except ValueError as error:
            form.add_error(None, str(error))
        else:
            record("audit.action.created", actor=request.user, organization=org, target=action)
            return redirect(reverse("audit:action_list"))
    return render(request, "audit/form.html", {
        "form": form, "title": "New action", "back": reverse("audit:action_list"),
    })


@login_required
def action_detail(request, pk):
    return _detail(request, Action, pk, title="Action", list_url=reverse("audit:action_list"),
                   fields=lambda a: [
                       ("Title", a.title), ("Issue", a.issue.title),
                       ("Owner", a.owner.email), ("Due", a.due_date),
                       ("Status", a.get_status_display()),
                   ])


# Project types (editable in the app by the organization's admin)

@role_required(*CAN_MANAGE_USERS)
def project_type_list(request):
    types = scoped_queryset(ProjectType, request.user)
    return _list(request, title="Project types", headers=["Name", "Code", "Custom fields"],
                 objects=types,
                 cells=lambda t: [t.name, t.code, len(t.custom_fields or [])],
                 detail_name="audit:project_type_edit",
                 create_name="audit:project_type_create")


@role_required(*CAN_MANAGE_USERS)
def project_type_create(request):
    org = request.user.organization
    form = ProjectTypeForm(request.POST or None, instance=ProjectType(organization=org))
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                project_type = form.save()
        except IntegrityError:
            form.add_error("code", "A project type with this code already exists.")
        else:
            record("project_type.created", actor=request.user, organization=org,
                   target=project_type)
            return redirect(reverse("audit:project_type_list"))
    return render(request, "audit/form.html", {
        "form": form, "title": "New project type",
        "back": reverse("audit:project_type_list"),
    })


@login_required
def project_type_edit(request, pk):
    project_type = get_scoped_or_404(ProjectType, request.user, pk=pk)
    require_role(request.user, CAN_MANAGE_USERS)
    form = ProjectTypeForm(request.POST or None, instance=project_type)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:
            form.add_error("code", "A project type with this code already exists.")
        else:
            record("project_type.updated", actor=request.user,
                   organization=request.user.organization, target=project_type)
            return redirect(reverse("audit:project_type_list"))
    return render(request, "audit/form.html", {
        "form": form, "title": f"Edit {project_type.name}",
        "back": reverse("audit:project_type_list"),
    })


# Report (CSV, read roles only, formula-safe, audited). Row types use the
# project type's labels.

@role_required(*READ_ROLES)
def audit_report(request):
    org = request.user.organization
    rows = [["type", "code", "title", "rating_or_result", "owner_or_status"]]
    for obj in scoped_queryset(Objective, request.user).select_related("project__project_type"):
        rows.append([obj.project.project_type.label("objective"), obj.code, obj.title, "", ""])
    for risk in scoped_queryset(Risk, request.user).select_related("owner", "project__project_type"):
        rows.append([risk.project.project_type.label("risk"), risk.code, risk.title,
                     f"{risk.likelihood} / {risk.impact}",
                     risk.owner.email if risk.owner else ""])
    for test in scoped_queryset(ControlTest, request.user).select_related(
            "control__project__project_type", "tester"):
        rows.append([test.control.project.project_type.label("control_test"),
                     test.control.code, test.round, test.get_result_display(), test.tester.email])
    for issue in scoped_queryset(Issue, request.user).select_related("owner", "project__project_type"):
        rows.append([issue.project.project_type.label("issue"), "", issue.title,
                     issue.severity, issue.get_status_display()])
    for action in scoped_queryset(Action, request.user).select_related(
            "owner", "issue__project__project_type"):
        rows.append([action.issue.project.project_type.label("action"), "", action.title,
                     action.get_status_display(), action.owner.email])

    buffer = io.StringIO()
    csv.writer(buffer).writerows([[_cell(c) for c in row] for row in rows])
    record("audit.report.exported", actor=request.user, organization=org)
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="audit-report.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
