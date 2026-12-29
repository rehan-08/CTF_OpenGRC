import hashlib
import os
import re
import uuid

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from core.audit import record
from core.models import Control, Evidence, User
from core.permissions import role_required
from evidence.checks import ACCEPTED_EXTENSIONS, MAX_BYTES, EvidenceRejected, validate
from evidence.forms import EvidenceUploadForm

R = User.Role
UPLOAD_ROLES = (R.ADMIN, R.PROJECT_MANAGER, R.AUDITOR, R.BUSINESS_USER)
DUPLICATE_MESSAGE = "This exact file is already uploaded to this control."


def _safe_name(name):
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    return base[:255] or "evidence"


def _mismatch(name, detected):
    ext = os.path.splitext(name or "")[1].lower().lstrip(".")
    return bool(ext) and ext not in ACCEPTED_EXTENSIONS.get(detected, set())


@role_required(*UPLOAD_ROLES)
def evidence_upload(request, pk):
    org = request.user.organization
    control = get_object_or_404(Control.objects.for_org(org), pk=pk)
    # Business users may upload only to controls they own. Others get 404.
    if request.user.role == R.BUSINESS_USER and control.owner_id != request.user.pk:
        raise Http404("Control not found")

    form = EvidenceUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        if upload.size > MAX_BYTES:
            form.add_error("file", "This file is larger than 10 MB.")
        else:
            data = upload.read()
            try:
                result = validate(data)
            except EvidenceRejected as error:
                form.add_error("file", error.message)
            else:
                digest = hashlib.sha256(data).hexdigest()
                if Evidence.objects.for_org(org).filter(control=control, sha256=digest).exists():
                    form.add_error("file", DUPLICATE_MESSAGE)
                else:
                    evidence = Evidence(
                        organization=org,
                        control=control,
                        uploaded_by=request.user,
                        original_filename=_safe_name(upload.name),
                        sha256=digest,
                        size_bytes=len(data),
                        status=Evidence.Status.CLEAN,
                        detected_type=result.detected,
                        type_mismatch=_mismatch(upload.name, result.detected),
                        extracted_text=result.extracted_text,
                    )
                    try:
                        with transaction.atomic():
                            # Random storage name with no extension: the name never decides anything.
                            evidence.file.save(uuid.uuid4().hex, ContentFile(data), save=False)
                            evidence.save()
                    except IntegrityError:
                        # A concurrent upload of the same file won. Remove the stored copy.
                        if evidence.file:
                            evidence.file.storage.delete(evidence.file.name)
                        form.add_error("file", DUPLICATE_MESSAGE)
                    else:
                        record("evidence.uploaded", actor=request.user, organization=org,
                               target=evidence, detected_type=result.detected)
                        return redirect(reverse("controls:detail", args=[control.pk]))

    return render(request, "evidence/upload.html", {"form": form, "control": control})
