"""User directory (the endpoint list's GET /users and GET /users/{id}).

Admins and auditors can read the directory. Auditors see limited fields only.
Another organization's user is 404; a non-listed role is 403.
"""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render

from core.models import User
from core.permissions import role_required
from core.scoping import get_scoped_or_404, scoped_queryset

DIRECTORY_ROLES = (User.Role.ADMIN, User.Role.AUDITOR)
PAGE_SIZE = 25


@login_required
@role_required(*DIRECTORY_ROLES)
def user_directory(request):
    users = scoped_queryset(User, request.user).order_by("email")
    page = Paginator(users, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "accounts/directory.html", {"page": page})


@login_required
@role_required(*DIRECTORY_ROLES)
def user_detail(request, pk):
    person = get_scoped_or_404(User, request.user, pk=pk)
    limited = request.user.role == User.Role.AUDITOR
    return render(request, "accounts/directory_detail.html", {
        "person": person, "limited": limited,
    })
