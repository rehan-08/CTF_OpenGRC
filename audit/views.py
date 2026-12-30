"""Audit pages (KAN-59). Every view is role-checked on the server and scoped to
the signed-in user's organization. Another organization's record is 404."""
import csv
import io

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from audit.forms import ControlTestForm, IssueForm, RiskForm
from audit.models import ControlTest, Issue, Risk
from core.audit import record
from core.models import User
from core.permissions import CAN_VIEW_ALL_CONTROLS, require_role, role_required
from core.scoping import get_scoped_or_404

R = User.Role
READ_ROLES = CAN_VIEW_ALL_CONTROLS                                   # business users get 403
WRITE_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR})     # viewers read only
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _list(request, *, title, headers, objects, cells, detail_name, create_name=None):
    rows = [(reverse(detail_name, args=[o.pk]), cells(o)) for o in objects]
    return render(request, "audit/list.html", {
        "title": title,
        "headers": headers,
        "rows": rows,
        "create_url": reverse(create_name) if create_name else None,
        "can_write": request.user.role in WRITE_ROLES,
    })


def _detail(request, model, pk, *, title, list_name, fields):
    # Another organization's record is 404 before any role is checked.
    obj = get_scoped_or_404(model, request.user, pk=pk)
    require_role(request.user, READ_ROLES)
    return render(request, "audit/detail.html", {
        "title": title, "back": reverse(list_name), "fields": fields(obj),
    })


def _create(request, form_class, *, title, list_name, action, extra=None):
    org = request.user.organization
    form = form_class(request.POST or None, organization=org)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.organization = org
        for field, value in (extra or {}).items():
            setattr(obj, field, value)
        try:
            with transaction.atomic():
                obj.save()          # model rules: links, ratings, rounds
                form.save_m2m()
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "A record with this code already exists in this project.")
        except ValueError:
            form.add_error(None, "That choice is not allowed for this organization.")
        else:
            record(f"audit.{action}.created", actor=request.user, organization=org, target=obj)
            return redirect(reverse(list_name))
    return render(request, "audit/form.html", {
        "form": form, "title": title, "back": reverse(list_name),
    })


def _cell(value):
    """Neutralise spreadsheet formulas in exported cells (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


# Risks

@role_required(*READ_ROLES)
def risk_list(request):
    risks = Risk.objects.for_org(request.user.organization).select_related("owner")
    return _list(
        request, title="Risks",
        headers=["Code", "Title", "Likelihood", "Impact", "Owner"],
        objects=risks,
        cells=lambda r: [r.code, r.title, r.likelihood, r.impact,
                         r.owner.email if r.owner else "unassigned"],
        detail_name="audit:risk_detail", create_name="audit:risk_create",
    )


@role_required(*WRITE_ROLES)
def risk_create(request):
    return _create(request, RiskForm, title="New risk",
                   list_name="audit:risk_list", action="risk")


@login_required
def risk_detail(request, pk):
    return _detail(
        request, Risk, pk, title="Risk", list_name="audit:risk_list",
        fields=lambda r: [
            ("Code", r.code), ("Title", r.title), ("Description", r.description),
            ("Project", r.project.name), ("Likelihood", r.likelihood), ("Impact", r.impact),
            ("Owner", r.owner.email if r.owner else ""),
            ("Linked controls", ", ".join(c.code for c in r.controls.all())),
        ],
    )


# Control tests

@role_required(*READ_ROLES)
def control_test_list(request):
    tests = ControlTest.objects.for_org(request.user.organization).select_related("control", "tester")
    return _list(
        request, title="Control tests",
        headers=["Control", "Round", "Result", "Tester", "Performed on"],
        objects=tests,
        cells=lambda t: [t.control.code, t.round, t.get_result_display(),
                         t.tester.email, t.performed_on or "-"],
        detail_name="audit:control_test_detail", create_name="audit:control_test_create",
    )


@role_required(*WRITE_ROLES)
def control_test_create(request):
    return _create(request, ControlTestForm, title="New control test",
                   list_name="audit:control_test_list", action="control_test",
                   extra={"tester": request.user})


@login_required
def control_test_detail(request, pk):
    return _detail(
        request, ControlTest, pk, title="Control test", list_name="audit:control_test_list",
        fields=lambda t: [
            ("Control", f"{t.control.code} {t.control.title}"), ("Round", t.round),
            ("Result", t.get_result_display()), ("Tester", t.tester.email),
            ("Performed on", t.performed_on), ("Notes", t.notes),
        ],
    )


# Issues

@role_required(*READ_ROLES)
def issue_list(request):
    issues = Issue.objects.for_org(request.user.organization).select_related("owner")
    return _list(
        request, title="Issues",
        headers=["Title", "Severity", "Status", "Owner", "Due"],
        objects=issues,
        cells=lambda i: [i.title, i.severity, i.get_status_display(),
                         i.owner.email if i.owner else "unassigned", i.due_date or "-"],
        detail_name="audit:issue_detail", create_name="audit:issue_create",
    )


@role_required(*WRITE_ROLES)
def issue_create(request):
    return _create(request, IssueForm, title="New issue",
                   list_name="audit:issue_list", action="issue")


@login_required
def issue_detail(request, pk):
    return _detail(
        request, Issue, pk, title="Issue", list_name="audit:issue_list",
        fields=lambda i: [
            ("Title", i.title), ("Description", i.description), ("Project", i.project.name),
            ("Control", i.control.code if i.control else ""), ("Severity", i.severity),
            ("Status", i.get_status_display()), ("Owner", i.owner.email if i.owner else ""),
            ("Due", i.due_date),
        ],
    )


# Report (CSV, read roles only, formula-safe, audited)

@role_required(*READ_ROLES)
def audit_report(request):
    org = request.user.organization
    rows = [["type", "code", "title", "rating_or_result", "owner_or_status"]]
    for risk in Risk.objects.for_org(org).select_related("owner"):
        rows.append(["risk", risk.code, risk.title, f"{risk.likelihood} / {risk.impact}",
                     risk.owner.email if risk.owner else ""])
    for test in ControlTest.objects.for_org(org).select_related("control", "tester"):
        rows.append(["control_test", test.control.code, test.round,
                     test.get_result_display(), test.tester.email])
    for issue in Issue.objects.for_org(org).select_related("owner"):
        rows.append(["issue", "", issue.title, issue.severity, issue.get_status_display()])

    buffer = io.StringIO()
    csv.writer(buffer).writerows([[_cell(c) for c in row] for row in rows])
    record("audit.report.exported", actor=request.user, organization=org)
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="audit-report.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
