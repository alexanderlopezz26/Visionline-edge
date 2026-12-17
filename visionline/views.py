import json
import uuid

from django.db.models import Count, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from . import plant_ops, station
from .middleware import loopback_only  # noqa: F401
from .models import Delivery, Inspection, Station


def body(request):
    if request.content_type != "application/json":
        raise ValueError("Expected application/json")
    payload = json.loads(request.body)
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return payload


def serialize(record, *, events=False):
    delivery = record.delivery
    data = {
        "id": record.id, "part_id": record.part_id, "image_reference": record.image_reference,
        "image_sha256": record.image_sha256, "model_version": record.model_version, "protocol": record.protocol,
        "threshold": record.threshold, "score": record.score, "decision": record.decision,
        "error": record.error, "inference_ms": record.inference_ms, "latency_ms": record.latency_ms,
        "created_at": record.created_at,
        "image_url": (f"/api/v1/inspections/{record.id}/image/"
                      if record.image_sha256 and record.error != "invalid_image" else None),
        "delivery": {
            "id": delivery.id, "status": delivery.status, "attempts": delivery.attempts,
            "duplicates": delivery.duplicate_count, "error": delivery.error,
            "applied_at": delivery.applied_at, "acknowledged_at": delivery.acknowledged_at,
            "expires_at": delivery.expires_at,
        },
    }
    if events:
        data["delivery"]["events"] = delivery.events
    return data


def counts():
    result = dict.fromkeys(["PASS", "FAIL", "ERROR"], 0)
    result.update((row["decision"], row["n"]) for row in
                  Inspection.objects.order_by().values("decision").annotate(n=Count("pk")))
    return result


def state(row):
    active_recipe = plant_ops.get_active_recipe()
    deployed_mv = plant_ops.get_deployed_model(active_recipe)
    drift = plant_ops.compute_drift_summary(active_recipe, window=30) if active_recipe is not None else None
    profile_summary = None
    if active_recipe is not None:
        profile_summary = {
            "plant": active_recipe.plant.plant_name,
            "line": active_recipe.plant.line_name,
            "station": active_recipe.plant.station_name,
            "camera": active_recipe.plant.camera_name,
            "source_type": active_recipe.plant.source_type,
            "recipe_id": str(active_recipe.id),
            "recipe_name": active_recipe.name,
            "product_code": active_recipe.product_code,
            "risk_profile": active_recipe.risk_profile,
            "zone_count": len(active_recipe.zones or []),
            "plc_dry_run": active_recipe.plc_dry_run,
            "model_tag": deployed_mv.version_tag if deployed_mv else "default-env",
            "drift_status": drift["status"] if drift else "healthy",
        }
    return {
        "state": row.state, "run_id": row.run_id, "mode": row.mode, "position": row.position,
        "total": len(row.files), "pending": Delivery.objects.filter(status="pending").exists(),
        "clock": "worker" if station.worker_is_active(row, timezone.now()) else "browser",
        "counts": counts(),
        "active_profile": profile_summary,
    }


def error(exc):
    return JsonResponse({"error": str(exc)}, status=409 if isinstance(exc, station.Conflict) else 400)


@ensure_csrf_cookie
@require_GET
def dashboard(request):
    return render(request, "station.html", {"nav_active": "station"})


@require_GET
def inputs(request):
    try:
        names = station.files()
    except OSError:
        return JsonResponse({"error": "The replay directory could not be read"}, status=503)
    return JsonResponse({"items": names})


@require_GET
def status(request):
    return JsonResponse(state(Station.objects.filter(pk=1).first() or Station()))


@require_POST
def commands(request):
    try:
        payload = body(request)
        action, mode = payload.get("action"), payload.get("mode")
        if not isinstance(action, str) or (mode is not None and not isinstance(mode, str)):
            raise ValueError("Invalid command")
        return JsonResponse(state(station.command(action, mode)))
    except (ValueError, UnicodeError) as exc:
        return error(exc)


@require_http_methods(["GET", "POST"])
def inspections(request):
    if request.method == "GET":
        rows = Inspection.objects.select_related("delivery").defer("preview")[:30]
        return JsonResponse({"items": [serialize(row) for row in rows]})
    try:
        payload = body(request)
        part_id, name = payload.get("part_id"), payload.get("image")
        if not isinstance(part_id, str) or not 1 <= len(part_id.strip()) <= 100:
            raise ValueError("Invalid part ID")
        if not part_id.isprintable():
            raise ValueError("Invalid part ID")
        if not isinstance(name, str) or not 1 <= len(name) <= 160:
            raise ValueError("Invalid image name")
        if not isinstance(payload.get("id"), str):
            raise ValueError("A request UUID is required")
        record, created = station.submit(uuid.UUID(payload["id"]), part_id.strip(), name)
        return JsonResponse(serialize(record, events=True), status=201 if created else 200)
    except (ValueError, UnicodeError) as exc:
        return error(exc)


@require_GET
def detail(request, key):
    record = get_object_or_404(Inspection.objects.select_related("delivery").defer("preview"), pk=key)
    return JsonResponse(serialize(record, events=True))


@require_GET
def preview(request, key):
    record = get_object_or_404(Inspection.objects.only("preview"), pk=key, preview__isnull=False)
    return HttpResponse(bytes(record.preview), content_type="image/png")


@require_GET
def metrics(request):
    communication = dict.fromkeys(["pending", "acknowledged", "timeout", "failed"], 0)
    communication.update((row["status"], row["n"]) for row in Delivery.objects.values("status").annotate(n=Count("pk")))
    return JsonResponse({
        "decisions": counts(), "communication": communication,
        "duplicate_receipts": Delivery.objects.aggregate(n=Sum("duplicate_count", default=0))["n"],
    })
