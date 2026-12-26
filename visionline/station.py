import io
import logging
import time
import uuid
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import controller, plant_ops
from .dataset import IMAGE_SUFFIXES
from .models import Delivery, Inspection, ReplayRun, Station
from .vision import PROTOCOL, Detector, InvalidImage, decision, decode, digest, effective_threshold, image_bytes

logger = logging.getLogger(__name__)
MAX_BATCH = 500
WORKER_INTERVAL = timedelta(milliseconds=500)
WORKER_TIMEOUT = timedelta(seconds=2)


class Conflict(ValueError):
    pass


def active_replay_root() -> Path:
    recipe = plant_ops.get_active_recipe()
    if (
        recipe is not None
        and recipe.plant.source_type == "directory_replay"
        and recipe.plant.source_uri
    ):
        try:
            return plant_ops.resolve_safe_path(recipe.plant.source_uri, must_exist=True, expect_dir=True)
        except ValueError:
            pass
    return settings.REPLAY_ROOT.resolve()


def files():
    root = active_replay_root()
    if not root.is_dir():
        return []
    return sorted(
        path.name for path in root.iterdir()
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in IMAGE_SUFFIXES
        and len(path.name) <= 160
    )[:MAX_BATCH]


def locked_station():
    return Station.objects.select_for_update().get_or_create(pk=1)[0]


def worker_is_active(station, now):
    return (station.worker_tick_at is not None
            and timedelta(0) <= now - station.worker_tick_at < WORKER_TIMEOUT)


@lru_cache(maxsize=4)
def load_model(path: Path, modified_ns: int, size: int):
    return Detector.load(path)


def get_detector(model_path: Path | None = None):
    path = model_path if model_path is not None else settings.MODEL_PATH
    stat = path.stat()
    return load_model(path, stat.st_mtime_ns, stat.st_size)


def inspect(inspection_id, part_id, name, *, replay_run_id=None):
    started = time.perf_counter_ns()
    active_recipe = plant_ops.get_active_recipe()
    deployed_mv = plant_ops.get_deployed_model(active_recipe)
    fields = {
        "score": None,
        "threshold": None,
        "decision": "ERROR",
        "protocol": PROTOCOL,
        "recipe": active_recipe,
        "model_version_record": deployed_mv,
        "telemetry": {},
    }
    raw_img = None
    try:
        root = active_replay_root()
        path = root / name
        if path.resolve().parent != root or path.is_symlink():
            raise InvalidImage("Image reference escaped replay directory")
        data = image_bytes(path)
        fields["image_sha256"] = digest(data)
        raw_img = decode(data, resize=False)
        thumbnail = raw_img.copy()
        thumbnail.thumbnail((640, 640))
        buffer = io.BytesIO()
        thumbnail.save(buffer, format="WEBP", quality=82, method=4)
        fields["preview"] = buffer.getvalue()
    except (OSError, ValueError, RuntimeError):
        fields["error"] = "invalid_image"
    else:
        inference = time.perf_counter_ns()
        try:
            model_path = (
                plant_ops.resolve_safe_path(deployed_mv.artifact_path, must_exist=True)
                if deployed_mv is not None
                else None
            )
            detector = get_detector(model_path)
            zones = active_recipe.zones if active_recipe is not None else None
            thresh = (
                effective_threshold(
                    detector.threshold,
                    risk_profile=active_recipe.risk_profile,
                    override=active_recipe.threshold_override,
                )
                if active_recipe is not None
                else detector.threshold
            )
            fields.update(threshold=thresh, model_version=detector.version, protocol=detector.protocol)
            score, telemetry, heatmap = detector.inspect_image(raw_img, zones=zones)
            result = decision(score, thresh)
            telemetry["threshold_margin"] = round(float(score - thresh), 5) if result != "ERROR" else None
            telemetry["heatmap_max"] = float(max(max(row) for row in heatmap)) if heatmap else 0.0
            telemetry["heatmap"] = heatmap
            fields.update(score=score if result != "ERROR" else None, decision=result, telemetry=telemetry)
            if result == "ERROR":
                fields["error"] = "invalid_score"
        except Exception:
            logger.exception("Inference failed for inspection %s", inspection_id)
            fields["error"] = "inference_failed"
        fields["inference_ms"] = (time.perf_counter_ns() - inference) / 1e6

    fields["latency_ms"] = (time.perf_counter_ns() - started) / 1e6
    record = Inspection.objects.create(
        id=inspection_id, part_id=part_id, image_reference=name, replay_run_id=replay_run_id, **fields
    )
    now = timezone.now()
    delivery = Delivery.objects.create(inspection=record, expires_at=now + controller.TTL, next_attempt=now)
    return record, delivery


@transaction.atomic
def submit(inspection_id, part_id, name):
    station = locked_station()
    previous = Inspection.objects.filter(pk=inspection_id).first()
    if previous:
        if (previous.part_id, previous.image_reference) != (part_id, name):
            raise Conflict("Idempotency key already names a different inspection")
        return previous, False
    if name not in files():
        raise ValueError("Select an image from the replay directory")
    record, delivery = inspect(inspection_id, part_id, name)
    controller.advance(delivery, station.mode, timezone.now())
    return record, True


@transaction.atomic
def command(action, mode=None, *, worker=False):
    station = locked_station()
    previous_state = station.state
    if action == "mode":
        if mode not in controller.MODES:
            raise ValueError("Choose a controller scenario")
        station.mode = mode
    elif action == "start":
        if station.state == "running":
            raise Conflict("Replay is already running")
        station.files = files()
        if not station.files:
            raise Conflict("No replay images are available")
        station.state, station.run_id, station.position = "running", uuid.uuid4(), 0
        ReplayRun.objects.create(id=station.run_id, inputs=station.files)
    elif action == "stop":
        if station.state == "running":
            station.state = "stopped"
    elif action == "tick":
        now = timezone.now()
        if worker_is_active(station, now):
            if not worker or now - station.worker_tick_at < WORKER_INTERVAL:
                return station
        if worker:
            station.worker_tick_at = now
        pending = list(
            Delivery.objects.filter(status="pending").select_related("inspection")
            .defer("inspection__preview")
            .order_by("created_at")[:MAX_BATCH]
        )
        for delivery in pending:
            controller.advance(delivery, station.mode, now)
        if station.state == "running" and not Delivery.objects.filter(status="pending").exists():
            if station.position < len(station.files):
                position = station.position
                name = station.files[position]
                inspection_id = uuid.uuid5(station.run_id, str(position))
                part_id = f"{station.run_id.hex[:8]}-{position + 1:03d}"
                replay_run_id = ReplayRun.objects.filter(pk=station.run_id).values_list("id", flat=True).first()
                _, delivery = inspect(inspection_id, part_id, name, replay_run_id=replay_run_id)
                controller.advance(delivery, station.mode, timezone.now())
                station.position += 1
            if station.position == len(station.files) and not Delivery.objects.filter(status="pending").exists():
                station.state = "complete"
    else:
        raise ValueError("Unknown station command")
    if previous_state == "running" and station.state in {"stopped", "complete"}:
        ReplayRun.objects.filter(pk=station.run_id).update(state=station.state, ended_at=timezone.now())
    station.save(update_fields=["state", "position", "worker_tick_at"] if action == "tick" else None)
    return station
