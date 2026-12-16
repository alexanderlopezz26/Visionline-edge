from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .models import ReplayRun

PAGE_SIZE = 25


@require_GET
def history(request):
    page = Paginator(ReplayRun.objects.all(), PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "replay_history.html", {"page_obj": page, "nav_active": "replays"})


@require_GET
def detail(request, key):
    run = get_object_or_404(ReplayRun, pk=key)
    rows = run.inspections.all()
    decisions = dict.fromkeys(("PASS", "FAIL", "ERROR"), 0)
    deliveries = dict.fromkeys(("pending", "acknowledged", "timeout", "failed", "unavailable"), 0)
    groups = rows.order_by().values("decision", "delivery__status").annotate(count=Count("pk"))
    for group in groups:
        decisions[group["decision"]] += group["count"]
        deliveries[group["delivery__status"] or "unavailable"] += group["count"]
    page = Paginator(rows.select_related("delivery").defer("preview", "delivery__events"), PAGE_SIZE)
    processed = sum(decisions.values())
    return render(request, "replay_detail.html", {
        "nav_active": "replays",
        "run": run,
        "processed": processed,
        "outcomes": {**decisions, "Unprocessed": len(run.inputs) - processed},
        "deliveries": deliveries,
        "page_obj": page.get_page(request.GET.get("page")),
    })
