import logging

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.forms import AcceptInviteForm, InviteForm, LoginForm
from accounts.passwords import upgrade_password_if_needed
from accounts.services import (
    clear_failed_logins,
    create_invite,
    hash_token,
    record_failed_login,
)
from core.audit import record
from core.models import Invite, User
from core.permissions import CAN_MANAGE_USERS, role_required
from notifications.invite_mail import queue_invite_email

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
            upgrade_password_if_needed(user, password)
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
        now = timezone.now()
        # A newer invite replaces any pending one for this address: the older link stops working.
        superseded = Invite.objects.for_org(organization).filter(
            email=email, accepted_at__isnull=True, expires_at__gt=now
        ).update(expires_at=now)
        raw = create_invite(
            organization=organization,
            email=email,
            role=form.cleaned_data["role"],
            created_by=request.user,
        )
        link = request.build_absolute_uri(reverse("accounts:invite_accept", args=[raw]))
        # Sent in this request, best effort. The link is never queued, because the
        # task table would keep it. Only the token's hash is stored.
        try:
            queue_invite_email(email, link, organization.name)
            mailed = True
        except Exception:
            mailed = False
            logging.getLogger("opengrc.accounts").warning(
                "invite email failed", extra={"event": "invite.email_failed"}
            )
        record("invite.created", actor=request.user, organization=organization,
               role=form.cleaned_data["role"], superseded=superseded, mailed=mailed)
        return render(request, "accounts/invite_form.html", {
            "form": InviteForm(), "link": link, "invited": email, "emailed": mailed,
        })
    return render(request, "accounts/invite_form.html", {"form": form})


def invite_accept(request, token):
    invite = (
        Invite.objects.select_related("organization")
        .filter(token_hash=hash_token(token))
        .first()
    )
    if invite is None or not invite.is_usable():
        return render(request, "accounts/invite_accept.html", {"invalid": True}, status=400)

    # An account with this email already exists (for example it was created after the
    # invite was sent). Say so clearly, and leave this invite unused. Usernames are
    # unique across the whole database, so this check covers every organization.
    if User._base_manager.filter(email__iexact=invite.email).exists():
        return render(request, "accounts/invite_accept.html", {
            "invalid": True,
            "message": "An account with this email already exists. Sign in instead.",
        }, status=409)

    form = AcceptInviteForm(request.POST or None, email=invite.email)
    if request.method == "POST" and form.is_valid():
        try:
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
        except IntegrityError:
            # Another request created the account after the check above. The whole
            # step was rolled back, so the invite is still unused.
            return render(request, "accounts/invite_accept.html", {
                "invalid": True,
                "message": "An account with this email already exists. Sign in instead.",
            }, status=409)
        if claimed:
            return redirect("accounts:login")
        return render(request, "accounts/invite_accept.html", {"invalid": True}, status=400)

    return render(request, "accounts/invite_accept.html", {"form": form})
