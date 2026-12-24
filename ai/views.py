"""Read-only AI run log (KAN-73), shown in step 14 of the demo script."""
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render

from ai.models import AIExecution
from core.permissions import CAN_VIEW_AI_LOG, role_required

PAGE_SIZE = 50


def _runs_for(user):
    return AIExecution.objects.for_org(user.organization).select_related("user", "action_by")


@role_required(*CAN_VIEW_AI_LOG)
def run_list(request):
    runs = _runs_for(request.user)
    feature = request.GET.get("feature", "")
    result = request.GET.get("result", "")
    if feature and feature not in AIExecution.Feature.values:
        return HttpResponseBadRequest("Unknown feature filter.")
    if result and result not in AIExecution.Result.values:
        return HttpResponseBadRequest("Unknown result filter.")
    if feature:
        runs = runs.filter(feature=feature)
    if result:
        runs = runs.filter(result=result)

    page = Paginator(runs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "ai/run_list.html", {
        "page": page,
        "feature": feature,
        "result": result,
        "features": AIExecution.Feature.choices,
        "results": AIExecution.Result.choices,
    })


@role_required(*CAN_VIEW_AI_LOG)
def run_detail(request, pk):
    # Another organization's run is simply not found (404, never 403).
    run = get_object_or_404(_runs_for(request.user), pk=pk)
    return render(request, "ai/run_detail.html", {"run": run})
