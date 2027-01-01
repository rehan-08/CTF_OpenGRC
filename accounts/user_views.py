"""Account management pages. Role checked at the edge, rules in accounts.user_services."""
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts import user_services as services
from core.models import User
from core.permissions import CAN_MANAGE_USERS, role_required
from core.scoping import scoped_queryset
from core.services.errors import Conflict, InvalidInput

LIST_URL = "manage:user_list"


@role_required(*CAN_MANAGE_USERS)
def user_list(request):
    users = scoped_queryset(User, request.user).order_by("email")
    return render(request, "accounts/users.html", {"users": users, "roles": User.Role.choices})


def _run(request, action):
    try:
        action()
    except (InvalidInput, Conflict) as error:
        status = 409 if isinstance(error, Conflict) else 400
        return render(request, "audit/notice.html",
                      {"message": str(error), "back": reverse(LIST_URL)}, status=status)
    return redirect(LIST_URL)


@role_required(*CAN_MANAGE_USERS)
@require_POST
def user_deactivate(request, pk):
    return _run(request, lambda: services.update_user_active(request.user, pk, active=False))


@role_required(*CAN_MANAGE_USERS)
@require_POST
def user_reactivate(request, pk):
    return _run(request, lambda: services.update_user_active(request.user, pk, active=True))


@role_required(*CAN_MANAGE_USERS)
@require_POST
def user_role(request, pk):
    role = request.POST.get("role", "")
    return _run(request, lambda: services.update_user_role(request.user, pk, role=role))


from django.contrib.auth.decorators import login_required  # noqa: E402


@login_required
def me(request):
    """Your own profile (the endpoint list's GET /users/me, for any role)."""
    return render(request, "accounts/me.html", {"profile": request.user})
