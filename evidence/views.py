"""Evidence upload page (KAN-69). Thin: login at the edge, the rules in evidence.services."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from core.services.errors import Conflict, InvalidInput
from evidence import services
from evidence.checks import MAX_BYTES
from evidence.forms import EvidenceUploadForm


@login_required
def evidence_upload(request, pk):
    control = services.control_for_upload(request.user, pk)
    form = EvidenceUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        if upload.size > MAX_BYTES:
            form.add_error("file", "This file is larger than 10 MB.")
        else:
            try:
                services.store_evidence(request.user, control_pk=control.pk,
                                        name=upload.name, data=upload.read())
            except (InvalidInput, Conflict) as error:
                form.add_error("file", str(error))
            else:
                return redirect(reverse("controls:detail", args=[control.pk]))
    return render(request, "evidence/upload.html", {"form": form, "control": control})
