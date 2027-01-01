"""GET /evidence/<id>/download-url: a 5-minute link for CLEAN evidence.

Admins, auditors and the control owner may get a link. Viewers are refused (403).
The link is re-checked when used, so a user who loses access loses the link too.
"""
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

from core.models import Evidence, User
from core.scoping import scoped_queryset, visible_projects
from evidence.downloads import LINK_MAX_AGE, LINK_SALT


@login_required
@require_GET
def download_url(request, pk):
    user = request.user
    queryset = scoped_queryset(Evidence, user).select_related("control")
    if user.role == User.Role.BUSINESS_USER:
        queryset = queryset.filter(control__owner=user)
    else:
        queryset = queryset.filter(control__project__in=visible_projects(user))
    evidence = get_object_or_404(queryset, pk=pk, status=Evidence.Status.CLEAN)
    if user.role == User.Role.VIEWER:
        return JsonResponse({"error": "Viewers cannot download evidence."}, status=403)
    token = signing.dumps({"id": str(evidence.pk), "uid": user.pk}, salt=LINK_SALT)
    query = urlencode({"t": token})
    return JsonResponse({"url": f"/evidence/{evidence.pk}/file/?{query}",
                         "valid_for_seconds": LINK_MAX_AGE})
