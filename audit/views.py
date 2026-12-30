"""Audit pages (KAN-59). Thin: login and role at the edge, lookups through
core.scoping, the work in audit.services. Project types still save in their
view; they move to services in the next ticket."""
import csv
import io

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from audit import services
from audit.forms import (ActionForm, ControlTestForm, CustomFieldMixin, IssueForm,
                         ObjectiveForm, ProjectTypeForm, RiskForm, SampleForm)
from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.audit import record
from core.custom_fields import definitions_for
from core.models import ProjectType, User
from core.permissions import CAN_MANAGE_USERS, CAN_VIEW_ALL_CONTROLS, require_role, role_required
from core.scoping import get_scoped_or_404, scoped_queryset
from core.services.errors import Conflict, InvalidInput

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
    obj = get_scoped_or_404(model, request.user, pk=pk)   # another organization: 404
    require_role(request.user, READ_ROLES)                 # then the role: 403
    return render(request, "audit/detail.html", {
        "title": title, "back": list_url, "fields": fields(obj),
    })


def _custom_rows(obj, project_type, entity):
    return [(d["label"], obj.custom_values.get(d["key"], ""))
            for d in definitions_for(project_type, entity)]


def _form_for(request, form_class):
    kwargs = {"organization": request.user.organization}
    if issubclass(form_class, CustomFieldMixin):
        kwargs["project_id"] = request.POST.get("project") or request.GET.get("project")
    return form_class(request.POST or None, **kwargs)


def _page(request, form, *, title, back):
    return render(request, "audit/form.html", {"form": form, "title": title, "back": back})


def _cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


# Objectives

@role_required(*READ_ROLES)
def objective_list(request):
    objectives = scoped_queryset(Objective, request.user).select_related("project")
    return _list(request, title="Objectives", headers=["Code", "Title", "Project"],
                 objects=objectives, cells=lambda o: [o.code, o.title, o.project.name],
                 detail_name="audit:objective_detail", create_name="audit:objective_create")


@role_required(*WRITE_ROLES)
def objective_create(request):
    form = _form_for(request, ObjectiveForm)
    list_url = reverse("audit:objective_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_objective(request.user, project=data["project"], code=data["code"],
                                      title=data["title"], description=data["description"],
                                      custom_values=form.custom_values)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New objective", back=list_url)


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
    form = _form_for(request, RiskForm)
    list_url = reverse("audit:risk_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_risk(request.user, project=data["project"], code=data["code"],
                                 title=data["title"], description=data["description"],
                                 likelihood=data["likelihood"], impact=data["impact"],
                                 owner=data["owner"], objective=data["objective"],
                                 controls=data["controls"], custom_values=form.custom_values)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New risk", back=list_url)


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
    form = ControlTestForm(request.POST or None, organization=request.user.organization)
    list_url = reverse("audit:control_test_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_control_test(request.user, control=data["control"],
                                         round=data["round"], performed_on=data["performed_on"],
                                         result=data["result"], notes=data["notes"])
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New control test", back=list_url)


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
    form = SampleForm(request.POST or None, organization=request.user.organization)
    list_url = reverse("audit:sample_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_sample(request.user, control_test=data["control_test"],
                                   evidence=data["evidence"], sample_ref=data["sample_ref"],
                                   result=data["result"], notes=data["notes"])
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New sample", back=list_url)


@login_required
def sample_detail(request, pk):
    return _detail(request, Sample, pk, title="Sample", list_url=reverse("audit:sample_list"),
                   fields=lambda s: [
                       ("Reference", s.sample_ref), ("Control test", str(s.control_test)),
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
    form = _form_for(request, IssueForm)
    list_url = reverse("audit:issue_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_issue(request.user, project=data["project"], control=data["control"],
                                  title=data["title"], description=data["description"],
                                  severity=data["severity"], status=data["status"],
                                  owner=data["owner"], due_date=data["due_date"],
                                  custom_values=form.custom_values)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New issue", back=list_url)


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


# Actions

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
    form = ActionForm(request.POST or None, organization=request.user.organization)
    list_url = reverse("audit:action_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_action(request.user, issue=data["issue"], owner=data["owner"],
                                   title=data["title"], due_date=data["due_date"])
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New action", back=list_url)


@login_required
def action_detail(request, pk):
    return _detail(request, Action, pk, title="Action", list_url=reverse("audit:action_list"),
                   fields=lambda a: [
                       ("Title", a.title), ("Issue", a.issue.title), ("Owner", a.owner.email),
                       ("Due", a.due_date), ("Status", a.get_status_display()),
                   ])


# Project types (still saved in the view; next ticket moves them to services)

@role_required(*CAN_MANAGE_USERS)
def project_type_list(request):
    types = scoped_queryset(ProjectType, request.user)
    return _list(request, title="Project types", headers=["Name", "Code", "Custom fields"],
                 objects=types, cells=lambda t: [t.name, t.code, len(t.custom_fields or [])],
                 detail_name="audit:project_type_edit", create_name="audit:project_type_create")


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
    return _page(request, form, title="New project type",
                 back=reverse("audit:project_type_list"))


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
    return _page(request, form, title=f"Edit {project_type.name}",
                 back=reverse("audit:project_type_list"))


# Report (CSV, read roles only, formula-safe, audited, labels from the project type)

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
