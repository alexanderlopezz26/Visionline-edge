import csv
import io
import json
import threading
import time
import uuid

from django.conf import settings
from django.db.models import Count, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from . import plant_ops, station
from .middleware import is_remote_request, loopback_only  # noqa: F401
from .models import Delivery, Inspection, Station

_UPLOAD_WINDOW_SECONDS = 300.0
_UPLOAD_MAX_ATTEMPTS = 20
_UPLOAD_MAX_TRACKED_KEYS = 1024
_upload_lock = threading.Lock()
_upload_attempts: dict[str, list[float]] = {}


def _upload_client_key(request) -> str:
    if is_remote_request(request):
        cf_ip = (request.META.get("HTTP_CF_CONNECTING_IP") or "").strip()
        if cf_ip:
            return cf_ip[:64]
    if getattr(settings, "VISIONLINE_DEPLOYMENT_MODE", "local") == "web":
        xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
        if xff:
            return xff[:64]
    return (request.META.get("REMOTE_ADDR") or "local").strip()[:64] or "local"


def _allow_upload_request(request) -> bool:
    key = _upload_client_key(request)
    now_ts = time.monotonic()
    cutoff = now_ts - _UPLOAD_WINDOW_SECONDS
    with _upload_lock:
        if len(_upload_attempts) >= _UPLOAD_MAX_TRACKED_KEYS and key not in _upload_attempts:
            stale = [k for k, ts_list in _upload_attempts.items() if not ts_list or ts_list[-1] <= cutoff]
            for k in stale:
                _upload_attempts.pop(k, None)
            if len(_upload_attempts) >= _UPLOAD_MAX_TRACKED_KEYS:
                _upload_attempts.pop(next(iter(_upload_attempts)), None)
        recent = [ts for ts in _upload_attempts.get(key, []) if ts > cutoff]
        if len(recent) >= _UPLOAD_MAX_ATTEMPTS:
            _upload_attempts[key] = recent
            return False
        recent.append(now_ts)
        _upload_attempts[key] = recent
        return True


def body(request):
    if request.content_type != "application/json":
        raise ValueError("Expected application/json")
    payload = json.loads(request.body)
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return payload


def serialize(record, *, events=False, include_telemetry=False):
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
    if events or include_telemetry:
        tel = record.telemetry if isinstance(record.telemetry, dict) else {}
        data["telemetry"] = tel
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


def _recent_inspections_payload(limit=30):
    rows = list(Inspection.objects.select_related("delivery").defer("preview")[:limit])
    return [serialize(row, include_telemetry=(idx == 0)) for idx, row in enumerate(rows)]


def _wants_inspections(request, payload=None):
    return (
        request.GET.get("include") == "inspections"
        or request.headers.get("X-VisionLine-Include") == "inspections"
        or (isinstance(payload, dict) and payload.get("include") == "inspections")
    )


@require_GET
def status(request):
    payload = state(Station.objects.filter(pk=1).first() or Station())
    if _wants_inspections(request):
        payload["items"] = _recent_inspections_payload(30)
    return JsonResponse(payload)


@require_POST
def commands(request):
    try:
        payload = body(request)
        action, mode = payload.get("action"), payload.get("mode")
        if not isinstance(action, str) or (mode is not None and not isinstance(mode, str)):
            raise ValueError("Invalid command")
        result = state(station.command(action, mode))
        if _wants_inspections(request, payload):
            result["items"] = _recent_inspections_payload(30)
        return JsonResponse(result)
    except (ValueError, UnicodeError) as exc:
        return error(exc)


@require_http_methods(["GET", "POST"])
def inspections(request):
    if request.method == "GET":
        decision_filter = (request.GET.get("decision") or "").strip().upper()
        query = (request.GET.get("q") or "").strip()[:100]
        try:
            limit = min(max(int(request.GET.get("limit") or "30"), 1), 200)
            offset = max(int(request.GET.get("offset") or "0"), 0)
        except ValueError:
            return JsonResponse({"error": "Invalid limit or offset"}, status=400)
        qs = Inspection.objects.select_related("delivery").defer("preview")
        if decision_filter in {"PASS", "FAIL", "ERROR"}:
            qs = qs.filter(decision=decision_filter)
        if query:
            qs = qs.filter(part_id__icontains=query)
        rows = list(qs[offset:offset + limit])
        return JsonResponse({"items": [serialize(row, include_telemetry=(idx == 0)) for idx, row in enumerate(rows)]})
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


@require_POST
def upload_inspection(request):
    """Inspect a user-uploaded PNG/JPEG image directly (strips EXIF via RGB decode)."""
    from .vision import MAX_BYTES, InvalidImage, decision as score_decision, decode, digest

    if not _allow_upload_request(request):
        return JsonResponse({"error": "Too many upload requests. Please wait a few minutes."}, status=429)

    uploaded = request.FILES.get("image")
    if uploaded is None:
        return JsonResponse({"error": "Image file is required."}, status=400)
    if uploaded.size <= 0 or uploaded.size > MAX_BYTES:
        return JsonResponse({"error": "Image must be between 1 byte and 8 MiB."}, status=413)
    raw = uploaded.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return JsonResponse({"error": "Image must be between 1 byte and 8 MiB."}, status=413)
    part_id = (request.POST.get("part_id") or f"WEB-{uuid.uuid4().hex[:8].upper()}").strip()[:100]
    if not part_id or not part_id.isprintable():
        return JsonResponse({"error": "Invalid part ID."}, status=400)
    try:
        started = time.perf_counter_ns()
        clean_img = decode(raw, resize=False)
        detector = station.get_detector()
        score, telemetry, heatmap = detector.inspect_image(clean_img)
        elapsed_ms = round((time.perf_counter_ns() - started) / 1_000_000, 3)
        telemetry_payload = dict(telemetry or {})
        telemetry_payload["heatmap"] = heatmap
        preview_buf = io.BytesIO()
        clean_img.thumbnail((384, 384))
        clean_img.save(preview_buf, format="WEBP", quality=82)
        record = Inspection.objects.create(
            id=uuid.uuid4(),
            part_id=part_id,
            image_reference=f"upload:{(uploaded.name or 'image')[:80]}",
            image_sha256=digest(raw),
            model_version=detector.version,
            protocol=detector.protocol,
            threshold=detector.threshold,
            score=score,
            decision=score_decision(score, detector.threshold),
            inference_ms=elapsed_ms,
            latency_ms=elapsed_ms,
            preview=preview_buf.getvalue(),
            telemetry=telemetry_payload,
        )
        now_ts = timezone.now()
        Delivery.objects.create(
            inspection=record,
            status="acknowledged",
            attempts=1,
            expires_at=now_ts,
            next_attempt=now_ts,
            acknowledged_at=now_ts,
            events=[{"status": "web_upload"}],
        )
        return JsonResponse(serialize(record, events=True, include_telemetry=True), status=201)
    except InvalidImage as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_GET
def detail(request, key):
    record = get_object_or_404(Inspection.objects.select_related("delivery").defer("preview"), pk=key)
    return JsonResponse(serialize(record, events=True))


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def _csv_safe(value):
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip("\ufeff \t")
    if stripped.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


@require_GET
def preview(request, key):
    record = get_object_or_404(Inspection.objects.only("preview"), pk=key, preview__isnull=False)
    raw = bytes(record.preview)
    etag = f'"{key}"'
    if request.headers.get("If-None-Match") == etag:
        resp = HttpResponse(status=304)
        resp["ETag"] = etag
        resp["Cache-Control"] = "private, max-age=31536000, immutable"
        resp["Vary"] = "Cookie"
        return resp
    content_type = "image/webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else "image/png"
    resp = HttpResponse(raw, content_type=content_type)
    resp["ETag"] = etag
    resp["Cache-Control"] = "private, max-age=31536000, immutable"
    resp["Vary"] = "Cookie"
    return resp


@require_GET
def export_inspections(request):
    fmt = request.GET.get("format", "csv").strip().lower()
    if fmt not in {"csv", "jsonl"}:
        return JsonResponse({"error": "Supported export formats are csv and jsonl"}, status=400)
    raw_limit = request.GET.get("limit", "500") or "500"
    try:
        limit = min(max(int(raw_limit), 1), 2000)
    except ValueError:
        return JsonResponse({"error": "Invalid limit parameter"}, status=400)
    rows = list(Inspection.objects.select_related("delivery").defer("preview")[:limit])
    if fmt == "jsonl":
        lines = []
        for row in rows:
            item = serialize(row, include_telemetry=False)
            item["id"] = str(item["id"])
            item["created_at"] = row.created_at.isoformat()
            item["delivery"]["id"] = str(item["delivery"]["id"])
            for ts_key in ("applied_at", "acknowledged_at", "expires_at"):
                val = item["delivery"].get(ts_key)
                if val is not None:
                    item["delivery"][ts_key] = val.isoformat()
            lines.append(json.dumps(item, ensure_ascii=False))
        resp = HttpResponse("\n".join(lines) + ("\n" if lines else ""), content_type="application/x-ndjson; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="visionline-inspections.jsonl"'
        return resp
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "created_at", "part_id", "image_reference", "decision",
        "score", "threshold", "inference_ms", "latency_ms", "model_version",
        "delivery_status", "delivery_attempts", "error",
    ])
    for row in rows:
        writer.writerow([
            str(row.id), row.created_at.isoformat(), _csv_safe(row.part_id), _csv_safe(row.image_reference),
            _csv_safe(row.decision), row.score, row.threshold, row.inference_ms, row.latency_ms,
            _csv_safe(row.model_version), _csv_safe(row.delivery.status), row.delivery.attempts,
            _csv_safe(row.error),
        ])
    resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="visionline-inspections.csv"'
    return resp


@require_GET
def metrics(request):
    communication = dict.fromkeys(["pending", "acknowledged", "timeout", "failed"], 0)
    communication.update((row["status"], row["n"]) for row in Delivery.objects.values("status").annotate(n=Count("pk")))
    return JsonResponse({
        "decisions": counts(), "communication": communication,
        "duplicate_receipts": Delivery.objects.aggregate(n=Sum("duplicate_count", default=0))["n"],
    })
