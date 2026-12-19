from django.http import Http404
from django.shortcuts import get_object_or_404, render

from core.models import Control
from core.permissions import ALL_ROLES, CAN_VIEW_ALL_CONTROLS, role_required


@role_required(*ALL_ROLES)
def control_list(request):
    controls = Control.objects.for_org(request.user.organization).select_related("owner", "project")
    if request.user.role not in CAN_VIEW_ALL_CONTROLS:
        controls = controls.filter(owner=request.user)
    return render(request, "controls/list.html", {"controls": controls})


@role_required(*ALL_ROLES)
def control_detail(request, pk):
    # Another organization's control is simply not found (404, never 403).
    queryset = Control.objects.for_org(request.user.organization).select_related("owner", "project")
    control = get_object_or_404(queryset, pk=pk)
    if request.user.role not in CAN_VIEW_ALL_CONTROLS and control.owner_id != request.user.pk:
        raise Http404("Control not found")
    return render(request, "controls/detail.html", {"control": control})
