"""Business users see only published issues assigned to them (architecture 6.2)."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from audit.models import Issue
from core.scoping import scoped_queryset


@login_required
def my_issues(request):
    rows = (scoped_queryset(Issue, request.user)
            .filter(owner=request.user)
            .exclude(status=Issue.Status.DRAFT)
            .order_by("due_date"))
    return render(request, "audit/my_issues.html", {"issues": rows})
