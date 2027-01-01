"""API client pages and the signed integration endpoint.

Errors are JSON with a plain message. Rules live in integrations.services and
core.scoping; these views read input and return results."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from audit.models import Control
from core.models import User
from core.scoping import organization_queryset, scoped_queryset
from core.services.errors import Conflict, InvalidInput
from integrations import services
from integrations.models import ApiClient


def _error(message, status):
    return JsonResponse({"error": message}, status=status)


@login_required
@require_POST
def api_client_create(request):
    try:
        client, secret = services.create_api_client(request.user, name=request.POST.get("name", ""))
    except PermissionDenied:
        return _error("Admins only.", 403)
    except InvalidInput as error:
        return _error(str(error), 400)
    return JsonResponse({"id": str(client.pk), "client_id": client.client_id, "secret": secret,
                         "note": "Store this secret now. It is not shown again."}, status=201)


@login_required
@require_GET
def api_client_list(request):
    if request.user.role != User.Role.ADMIN:
        return _error("Admins only.", 403)
    rows = [{"id": str(c.pk), "name": c.name, "client_id": c.client_id,
             "disabled": c.disabled_at is not None}
            for c in scoped_queryset(ApiClient, request.user)]
    return JsonResponse({"clients": rows})


@login_required
@require_POST
def api_client_rotate(request, pk):
    try:
        client, secret = services.rotate_secret(request.user, pk)
    except PermissionDenied:
        return _error("Admins only.", 403)
    except Http404:
        return _error("Not found.", 404)
    except Conflict as error:
        return _error(str(error), 409)
    return JsonResponse({"client_id": client.client_id, "secret": secret,
                         "old_secret_valid_for_seconds": 600})


@login_required
@require_POST
def api_client_disable(request, pk):
    try:
        services.disable_api_client(request.user, pk)
    except PermissionDenied:
        return _error("Admins only.", 403)
    except Conflict as error:
        return _error(str(error), 409)
    return JsonResponse({"disabled": True})


@csrf_exempt  # a machine client signs each request instead of using a browser session
@require_GET
def integration_controls(request):
    client = services.verify_signed_request(
        client_id=request.headers.get("X-Client-Id", ""),
        method=request.method,
        path=request.path,
        timestamp=request.headers.get("X-Timestamp", ""),
        signature=request.headers.get("X-Signature", ""),
        scope="controls:read",
    )
    if client is None:
        return _error("Signature, time or client not valid.", 401)
    rows = [{"code": c.code, "title": c.title, "project": str(c.project_id)}
            for c in organization_queryset(Control, client.organization_id)]
    return JsonResponse({"controls": rows})
