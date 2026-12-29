"""Evidence download and preview (KAN-69).

Rules:
- Only CLEAN evidence is served. Pending or rejected rows return 404.
- Same visibility as the control. Another organization's file is 404.
  A business user gets 404 for a control they do not own.
- The content type comes from the type detected at upload, never from the file name.
- Only PNG and JPG are shown inline. Everything else is an attachment.
- Responses forbid sniffing and scripting, and are never cached.
"""
import re

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from core.audit import record
from core.models import Evidence, User
from core.permissions import ALL_ROLES, role_required

INLINE_TYPES = {"png": "image/png", "jpg": "image/jpeg"}
DOWNLOAD_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "eml": "message/rfc822",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


def _download_name(original):
    base = _UNSAFE.sub("_", original or "evidence")[-120:]
    return base.lstrip(".") or "evidence"


@role_required(*ALL_ROLES)
def evidence_file(request, pk):
    org = request.user.organization
    queryset = Evidence.objects.for_org(org).select_related("control")
    if request.user.role == User.Role.BUSINESS_USER:
        queryset = queryset.filter(control__owner=request.user)
    evidence = get_object_or_404(queryset, pk=pk, status=Evidence.Status.CLEAN)
    record("evidence.downloaded", actor=request.user, organization=org, target=evidence)

    detected = evidence.detected_type
    content_type = (
        INLINE_TYPES.get(detected)
        or DOWNLOAD_TYPES.get(detected)
        or "application/octet-stream"
    )
    try:
        handle = evidence.file.open("rb")
    except FileNotFoundError as error:
        raise Http404("Evidence file not found") from error

    response = FileResponse(handle, content_type=content_type)
    disposition = "inline" if detected in INLINE_TYPES else "attachment"
    response["Content-Disposition"] = (
        f'{disposition}; filename="{_download_name(evidence.original_filename)}"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, no-store"
    return response
