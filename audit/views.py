"""Audit pages (KAN-59). Thin: login at the edge. Every record lookup goes through
core.scoping first (another organization's record is 404), then the role (403).
The rules and the writes live in audit.services."""
import csv
import io

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from audit import services
from audit.forms import (ActionForm, ControlTestForm, CustomFieldMixin, IssueForm,
                         ObjectiveForm, ProjectTypeForm, RiskForm, SampleForm)
from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.audit import record
from core.custom_fields import definitions_for
from core.models import ProjectType, User
from core.permissions import CAN_MANAGE_USERS, CAN_VIEW_ALL_CONTROLS, require_role, role_required
from core.scoping import get_scoped_or_404, scoped_queryset, visible_projects
from core.services.errors import Conflict, InvalidInput

READ_ROLES = CAN_VIEW_ALL_CONTROLS
WRITE_ROLES = services.WRITE_ROLES
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

LIST_URLS = {
    "objective": "audit:objective_list",
    "risk": "audit:risk_list",
    "control_test": "audit:control_test_list",
    "sample": "audit:sample_list",
    "issue": "audit:issue_list",
    "action": "audit:action_list",
}


# Shared helpers -------------------------------------------------------------

def _list(request, *, title, headers, objects, cells, detail_name, create_name=None):
    rows = [(reverse(detail_name, args=[o.pk]), cells(o)) for o in objects]
    return render(request, "audit/list.html", {
        "title": title, "headers": headers, "rows": rows,
        "create_url": reverse(create_name) if create_name else None,
        "can_write": request.user.role in WRITE_ROLES,
    })


def _detail(request, model, pk, *, key, title, fields):
    obj = get_scoped_or_404(model, request.user, pk=pk)   # another organization: 404
    require_role(request.user, READ_ROLES)                 # then the role: 403
    role = request.user.role
    return render(request, "audit/detail.html", {
        "title": title, "back": reverse(LIST_URLS[key]), "fields": fields(obj),
        "obj": obj, "key": key, "workflow": _workflow(request.user, key, obj),
        "edit_url": reverse(f"audit:{key}_edit", args=[obj.pk]) if role in WRITE_ROLES else None,
        "can_delete": role in services.DELETE_ROLES,
    })


def _edit(request, model, pk, form_class, key, *, title, update):
    obj = get_scoped_or_404(model, request.user, pk=pk)   # lookup first (404)
    require_role(request.user, WRITE_ROLES)                # then the role (403)
    mixin = issubclass(form_class, CustomFieldMixin)
    kwargs = {"organization": request.user.organization, "instance": obj}
    if mixin:
        kwargs["project_id"] = obj.project_id              # the project never changes on edit
    form = form_class(request.POST or None, **kwargs)
    # Only the editable fields reach the page (defence in depth; the service checks again).
    keep = set(services.EDITABLE[key]) | {"expected_version", "reason"}
    for name in list(form.fields):
        if name not in keep and not name.startswith("cf_"):
            del form.fields[name]
    form.fields["expected_version"].initial = str(obj.version)
    detail_url = reverse(f"audit:{key}_detail", args=[pk])

    if request.method == "POST" and form.is_valid():
        changes = {name: form.cleaned_data[name] for name in services.EDITABLE[key]}
        extra = {"custom_values": form.custom_values} if mixin else {}
        if key == "action":
            extra["reason"] = form.cleaned_data.get("reason", "")
        try:
            update(request.user, pk, expected_version=form.cleaned_data["expected_version"],
                   **extra, **changes)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(detail_url)
    return _page(request, form, title=f"Edit {title}", back=detail_url)


def _form_for(request, form_class):
    kwargs = {"organization": request.user.organization}
    if issubclass(form_class, CustomFieldMixin):
        kwargs["project_id"] = request.POST.get("project") or request.GET.get("project")
    return form_class(request.POST or None, **kwargs)


def _page(request, form, *, title, back):
    return render(request, "audit/form.html", {"form": form, "title": title, "back": back})


def _notice(request, message, *, back, status):
    return render(request, "audit/notice.html", {"message": message, "back": back}, status=status)


def _custom_rows(obj, project_type, entity):
    return [(d["label"], obj.custom_values.get(d["key"], ""))
            for d in definitions_for(project_type, entity)]


def _cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


# Objectives ------------------------------------------------------------------

@role_required(*READ_ROLES)
def objective_list(request):
    objectives = scoped_queryset(Objective, request.user).filter(project__in=visible_projects(request.user)).select_related("project")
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
    return _detail(request, Objective, pk, key="objective", title="Objective",
                   fields=lambda o: [("Code", o.code), ("Title", o.title),
                                     ("Description", o.description), ("Project", o.project.name)])


@login_required
def objective_edit(request, pk):
    return _edit(request, Objective, pk, ObjectiveForm, "objective",
                 title="objective", update=services.update_objective)


# Risks -----------------------------------------------------------------------

@role_required(*READ_ROLES)
def risk_list(request):
    risks = scoped_queryset(Risk, request.user).filter(project__in=visible_projects(request.user)).select_related("owner")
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
    return _detail(request, Risk, pk, key="risk", title="Risk",
                   fields=lambda r: [
                       ("Code", r.code), ("Title", r.title), ("Description", r.description),
                       ("Project", r.project.name), ("Likelihood", r.likelihood),
                       ("Impact", r.impact), ("Owner", r.owner.email if r.owner else ""),
                       ("Linked controls", ", ".join(c.code for c in r.controls.all())),
                   ] + _custom_rows(r, r.project.project_type, "risk"))


@login_required
def risk_edit(request, pk):
    return _edit(request, Risk, pk, RiskForm, "risk", title="risk", update=services.update_risk)


# Control tests ---------------------------------------------------------------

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
    return _detail(request, ControlTest, pk, key="control_test", title="Control test",
                   fields=lambda t: [
                       ("Control", f"{t.control.code} {t.control.title}"), ("Round", t.round),
                       ("Result", t.get_result_display()), ("Tester", t.tester.email),
                       ("Performed on", t.performed_on), ("Notes", t.notes),
                   ])


@login_required
def control_test_edit(request, pk):
    return _edit(request, ControlTest, pk, ControlTestForm, "control_test",
                 title="control test", update=services.update_control_test)


# Samples ---------------------------------------------------------------------

@role_required(*READ_ROLES)
def sample_list(request):
    samples = scoped_queryset(Sample, request.user).select_related("control_test__control")
    return _list(request, title="Samples", headers=["Reference", "Control", "Result"],
                 objects=samples,
                 cells=lambda s: [s.sample_ref, s.control_test.control.code, s.get_result_display()],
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
    return _detail(request, Sample, pk, key="sample", title="Sample",
                   fields=lambda s: [
                       ("Reference", s.sample_ref), ("Control test", str(s.control_test)),
                       ("Evidence", s.evidence.original_filename),
                       ("Result", s.get_result_display()), ("Notes", s.notes),
                   ])


@login_required
def sample_edit(request, pk):
    return _edit(request, Sample, pk, SampleForm, "sample", title="sample",
                 update=services.update_sample)


# Issues ----------------------------------------------------------------------

@role_required(*READ_ROLES)
def issue_list(request):
    issues = scoped_queryset(Issue, request.user).filter(project__in=visible_projects(request.user)).select_related("owner")
    return _list(request, title="Issues",
                 headers=["Title", "Severity", "Status", "Owner", "Due"], objects=issues,
                 cells=lambda i: [i.title, i.severity, i.get_status_display(),
                                  i.owner.email if i.owner else "unassigned", i.due_date or "-"],
                 detail_name="audit:issue_detail", create_name="audit:issue_create")


@role_required(*WRITE_ROLES)
def issue_create(request):
    form = _form_for(request, IssueForm)
    list_url = reverse("audit:issue_list")
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.create_issue(
                request.user, project=data["project"], control=data["control"],
                title=data["title"], description=data["description"], severity=data["severity"],
                owner=data["owner"], due_date=data["due_date"], date_found=data["date_found"],
                condition=data["condition"], criteria=data["criteria"], cause=data["cause"],
                effect=data["effect"], recommendation=data["recommendation"],
                custom_values=form.custom_values,
            )
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New issue", back=list_url)


@login_required
def issue_detail(request, pk):
    return _detail(request, Issue, pk, key="issue", title="Issue",
                   fields=lambda i: [
                       ("Title", i.title), ("Description", i.description), ("Condition", i.condition),
                       ("Criteria", i.criteria), ("Cause", i.cause), ("Effect", i.effect),
                       ("Recommendation", i.recommendation), ("Date found", i.date_found),
                       ("Project", i.project.name),
                       ("Control", i.control.code if i.control else ""),
                       ("Severity", i.severity), ("Status", i.get_status_display()),
                       ("Owner", i.owner.email if i.owner else ""), ("Due", i.due_date),
                   ] + _custom_rows(i, i.project.project_type, "issue"))


@login_required
def issue_edit(request, pk):
    return _edit(request, Issue, pk, IssueForm, "issue", title="issue",
                 update=services.update_issue)


# Actions ---------------------------------------------------------------------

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
    form.fields.pop("status", None)          # a new action always starts Open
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
    fields = lambda a: [
        ("Title", a.title), ("Issue", a.issue.title), ("Owner", a.owner.email),
        ("Due", a.due_date), ("Status", a.get_status_display()),
        ("Submission note", a.submission_note), ("Auditor comment", a.auditor_comment),
        ("Overdue", "Yes" if a.is_overdue else "No"),
    ]
    if request.user.role == User.Role.BUSINESS_USER:
        # A business user reads only their own actions, on published issues (architecture 6.2).
        obj = get_object_or_404(
            scoped_queryset(Action, request.user).filter(owner=request.user)
            .exclude(issue__status=Issue.Status.DRAFT), pk=pk)
        return render(request, "audit/detail.html", {
            "title": "Action", "back": reverse("audit:my_actions"), "fields": fields(obj),
            "obj": obj, "key": "action", "workflow": _workflow(request.user, "action", obj),
            "edit_url": None, "can_delete": False,
        })
    return _detail(request, Action, pk, key="action", title="Action", fields=fields)


@login_required
def action_edit(request, pk):
    return _edit(request, Action, pk, ActionForm, "action", title="action",
                 update=services.update_action)


# Project types (admin only) ---------------------------------------------------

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
    list_url = reverse("audit:project_type_list")
    if request.method == "POST" and form.is_valid():
        fields = {name: form.cleaned_data[name] for name in services.EDITABLE["project_type"]}
        try:
            services.create_project_type(request.user, **fields)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title="New project type", back=list_url)


@login_required
def project_type_edit(request, pk):
    project_type = get_scoped_or_404(ProjectType, request.user, pk=pk)   # 404 first
    require_role(request.user, CAN_MANAGE_USERS)                         # then 403
    form = ProjectTypeForm(request.POST or None, instance=project_type)
    form.fields["expected_version"].initial = str(project_type.version)
    list_url = reverse("audit:project_type_list")
    if request.method == "POST" and form.is_valid():
        changes = {name: form.cleaned_data[name] for name in services.EDITABLE["project_type"]}
        try:
            services.update_project_type(request.user, pk,
                                         expected_version=form.cleaned_data["expected_version"],
                                         **changes)
        except (InvalidInput, Conflict) as error:
            form.add_error(None, str(error))
        else:
            return redirect(list_url)
    return _page(request, form, title=f"Edit {project_type.name}", back=list_url)


# Delete and restore (POST only, so a link cannot change anything) -------------

@login_required
@require_POST
def record_delete(request, model_key, pk):
    try:
        services.delete_record(request.user, model_key=model_key, pk=pk,
                               expected_version=request.POST.get("expected_version", ""))
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return _notice(request, str(error), back=reverse(LIST_URLS[model_key]), status=status)
    return redirect(reverse(LIST_URLS[model_key]))


@login_required
@require_POST
def record_restore(request, model_key, pk):
    try:
        services.restore_record(request.user, model_key=model_key, pk=pk)
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return _notice(request, str(error), back=reverse(LIST_URLS[model_key]), status=status)
    return redirect(reverse(LIST_URLS[model_key]))


# Report (CSV, read roles only, formula-safe, audited, labels from the project type)

@role_required(*READ_ROLES)
def audit_report(request):
    org = request.user.organization
    rows = [["type", "code", "title", "rating_or_result", "owner_or_status"]]
    for obj in scoped_queryset(Objective, request.user).filter(project__in=visible_projects(request.user)).select_related("project__project_type"):
        rows.append([obj.project.project_type.label("objective"), obj.code, obj.title, "", ""])
    for risk in scoped_queryset(Risk, request.user).filter(project__in=visible_projects(request.user)).select_related("owner", "project__project_type"):
        rows.append([risk.project.project_type.label("risk"), risk.code, risk.title,
                     f"{risk.likelihood} / {risk.impact}",
                     risk.owner.email if risk.owner else ""])
    for test in scoped_queryset(ControlTest, request.user).select_related(
            "control__project__project_type", "tester"):
        rows.append([test.control.project.project_type.label("control_test"),
                     test.control.code, test.round, test.get_result_display(), test.tester.email])
    for issue in scoped_queryset(Issue, request.user).filter(project__in=visible_projects(request.user)).select_related("owner", "project__project_type"):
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


HISTORY_BACK = {**LIST_URLS, "control": "controls:list", "evidence": "controls:list"}


@login_required
def record_history(request, model_key, pk):
    # The service checks the lookup first (404) and the role second (403).
    label, rows = services.history_for(request.user, model_key, pk)
    return render(request, "audit/history.html", {
        "label": label, "rows": rows, "back": reverse(HISTORY_BACK[model_key]),
    })


@role_required(*services.ADMIN_ROLES)
def deleted_list(request):
    return render(request, "audit/deleted.html", {
        "rows": services.list_deleted(request.user),
    })


@login_required
def record_delete_confirm(request, model_key, pk):
    obj = services.candidate_for_delete(request.user, model_key=model_key, pk=pk)
    return render(request, "audit/confirm_delete.html", {
        "obj": obj, "key": model_key, "label": type(obj).__name__,
        "name": services.record_name(obj), "back": reverse(LIST_URLS[model_key]),
    })


# Issue and action workflow (architecture section 8.3). Every step is a POST.
# The service checks: lookup (404), role (403), version (409), data (400), state (409).

def _version(request):
    return request.POST.get("expected_version", "")


def _step(request, step, back):
    try:
        step()
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return _notice(request, str(error), back=back, status=status)
    return redirect(back)


@login_required
@require_POST
def issue_publish(request, pk):
    back = reverse("audit:issue_detail", args=[pk])
    return _step(request, lambda: services.publish_issue(
        request.user, pk, expected_version=_version(request)), back)


@login_required
@require_POST
def issue_close(request, pk):
    back = reverse("audit:issue_detail", args=[pk])
    return _step(request, lambda: services.close_issue(
        request.user, pk, expected_version=_version(request)), back)


@login_required
@require_POST
def action_submit(request, pk):
    back = reverse("audit:action_detail", args=[pk])
    note = request.POST.get("note", "")
    return _step(request, lambda: services.submit_action(
        request.user, pk, expected_version=_version(request), note=note), back)


@login_required
@require_POST
def action_close(request, pk):
    back = reverse("audit:action_detail", args=[pk])
    return _step(request, lambda: services.close_action(
        request.user, pk, expected_version=_version(request)), back)


@login_required
@require_POST
def action_reject(request, pk):
    back = reverse("audit:action_detail", args=[pk])
    comment = request.POST.get("comment", "")
    return _step(request, lambda: services.reject_action(
        request.user, pk, expected_version=_version(request), comment=comment), back)


@login_required
def my_actions(request):
    return render(request, "audit/my_actions.html", {"actions": services.my_actions(request.user)})


def _step_button(label, url, obj, *, field=None, field_label=""):
    return {"label": label, "url": url, "field": field,
            "field_label": field_label, "version": obj.version}


def _workflow(user, key, obj):
    """The next steps this user may take right now. The service checks again on the POST."""
    role, steps = user.role, []
    if key == "issue":
        if obj.status == Issue.Status.DRAFT and role in services.PUBLISH_ROLES:
            steps.append(_step_button("Publish", reverse("audit:issue_publish", args=[obj.pk]), obj))
        if obj.status == Issue.Status.OPEN and role in services.WRITE_ROLES:
            steps.append(_step_button("Close issue", reverse("audit:issue_close", args=[obj.pk]), obj))
    if key == "action":
        if (obj.status == Action.Status.OPEN and role in services.SUBMIT_ROLES
                and obj.owner_id == user.pk):
            steps.append(_step_button("Submit", reverse("audit:action_submit", args=[obj.pk]), obj,
                                      field="note", field_label="Submission note"))
        if obj.status == Action.Status.SUBMITTED and role in services.WRITE_ROLES:
            steps.append(_step_button("Close action", reverse("audit:action_close", args=[obj.pk]), obj))
            steps.append(_step_button("Reject", reverse("audit:action_reject", args=[obj.pk]), obj,
                                      field="comment", field_label="Reason for rejecting"))
    return steps
