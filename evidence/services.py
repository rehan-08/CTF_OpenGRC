"""Evidence use cases (KAN-69): who may upload where, the checks, storing the file.

The content checks live in evidence/checks.py. Lookups go through core.scoping:
another organization's control is 404, a missing role is 403, and a business
user's control that they do not own is 404.
"""
import hashlib
import os
import re
import uuid

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import Http404

from core.audit import record
from core.models import Control, Evidence, User
from core.scoping import get_scoped_or_404, scoped_queryset
from core.services.errors import Conflict, InvalidInput
from evidence.checks import ACCEPTED_EXTENSIONS, MAX_BYTES, EvidenceRejected, validate

R = User.Role
UPLOAD_ROLES = frozenset({R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.BUSINESS_USER})
DUPLICATE_MESSAGE = "This exact file is already uploaded to this control."


def _safe_name(name):
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    return base[:255] or "evidence"


def _mismatch(name, detected):
    ext = os.path.splitext(name or "")[1].lower().lstrip(".")
    return bool(ext) and ext not in ACCEPTED_EXTENSIONS.get(detected, set())


def control_for_upload(user, control_pk):
    """The control, if this user may upload to it. Used by the page and the upload."""
    control = get_scoped_or_404(Control, user, pk=control_pk)   # 404 first
    if user.role not in UPLOAD_ROLES:                              # then 403
        raise PermissionDenied
    if user.role == R.BUSINESS_USER and control.owner_id != user.pk:
        raise Http404("Control not found")                         # not theirs: same as missing
    return control


def _discard_file(evidence):
    if evidence.file:
        evidence.file.storage.delete(evidence.file.name)


def store_evidence(user, *, control_pk, name, data):
    control = control_for_upload(user, control_pk)
    if len(data) > MAX_BYTES:
        raise InvalidInput("This file is larger than 10 MB.")
    try:
        result = validate(data)
    except EvidenceRejected as error:
        raise InvalidInput(error.message) from error
    digest = hashlib.sha256(data).hexdigest()
    if scoped_queryset(Evidence, user).filter(control=control, sha256=digest).exists():
        raise Conflict(DUPLICATE_MESSAGE)

    evidence = Evidence(
        organization=user.organization, control=control, uploaded_by=user,
        original_filename=_safe_name(name), sha256=digest, size_bytes=len(data),
        status=Evidence.Status.CLEAN, detected_type=result.detected,
        type_mismatch=_mismatch(name, result.detected), extracted_text=result.extracted_text,
    )
    try:
        with transaction.atomic():
            # A random storage name with no extension: the uploaded name never decides anything.
            evidence.file.save(uuid.uuid4().hex, ContentFile(data), save=False)
            evidence.save()
            record("evidence.uploaded", actor=user, organization=user.organization,
                   target=evidence, detected_type=result.detected)
    except IntegrityError as error:
        _discard_file(evidence)
        raise Conflict(DUPLICATE_MESSAGE) from error
    except Exception:
        _discard_file(evidence)
        raise
    return evidence
