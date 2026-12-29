from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_q.tasks import async_task

from accounts.forms import AcceptInviteForm, InviteForm, LoginForm
from accounts.services import (
    clear_failed_logins,
    create_invite,
    hash_token,
    record_failed_login,
)
from core.audit import record
from core.models import Invite, User
from core.permissions import CAN_MANAGE_USERS, role_required

# Same message for wrong password, unknown email, locked and deactivated accounts.
GENERIC_LOGIN_ERROR = "The email or password is incorrect."


def login_view(request):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)

    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].lower()
        password = form.cleaned_data["password"]
        candidate = User.objects.filter(email=email).first()

        if candidate is None:
            make_password(password)  # spend similar time as a real check
            user = None
        elif candidate.is_locked():
            user = None
        else:
            user = authenticate(request, username=candidate.username, password=password)

        if user is not None:
            clear_failed_logins(user)
            login(request, user)
            record("auth.login.succeeded", actor=user, organization=user.organization)
            return redirect(settings.LOGIN_REDIRECT_URL)

        if candidate is not None and not candidate.is_locked():
            record_failed_login(candidate.pk)
            record("auth.login.failed", organization=candidate.organization, target=candidate)
        form.add_error(None, GENERIC_LOGIN_ERROR)

    return render(request, "accounts/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("accounts:login")


@role_required(*CAN_MANAGE_USERS)
def invite_create(request):
    form = InviteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        organization = request.user.organization
        pending = Invite.objects.for_org(organization).filter(
            email=email, accepted_at__isnull=True, expires_at__gt=timezone.now()
        ).exists()
        if pending:
            form.add_error("email", "An invite for this email is already pending.")
            return render(request, "accounts/invite_form.html", {"form": form})
        raw = create_invite(
            organization=organization,
            email=email,
            role=form.cleaned_data["role"],
            created_by=request.user,
        )
        link = request.build_absolute_uri(reverse("accounts:invite_accept", args=[raw]))
        async_task("notifications.emails.send_invite_email", email, link, organization.name)
        record("invite.created", actor=request.user, organization=organization, role=form.cleaned_data["role"])
        return render(
            request,
            "accounts/invite_form.html",
            {"form": InviteForm(), "link": link, "invited": email},
        )
    return render(request, "accounts/invite_form.html", {"form": form})


def invite_accept(request, token):
    invite = (
        Invite.objects.select_related("organization")
        .filter(token_hash=hash_token(token))
        .first()
    )
    if invite is None or not invite.is_usable():
        return render(request, "accounts/invite_accept.html", {"invalid": True}, status=400)

    form = AcceptInviteForm(request.POST or None, email=invite.email)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            # Single use: only one request can flip accepted_at from NULL.
            claimed = Invite.all_objects.filter(
                pk=invite.pk, accepted_at__isnull=True
            ).update(accepted_at=timezone.now())
            if claimed:
                user = User(
                    username=invite.email,
                    email=invite.email,
                    first_name=form.cleaned_data["first_name"],
                    last_name=form.cleaned_data["last_name"],
                    organization=invite.organization,
                    role=invite.role,
                )
                user.set_password(form.cleaned_data["password"])
                user.save()
        if claimed:
            return redirect("accounts:login")
        return render(request, "accounts/invite_accept.html", {"invalid": True}, status=400)

    return render(request, "accounts/invite_accept.html", {"form": form})
