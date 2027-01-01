from __future__ import annotations

import json
import random
import re
import time
import uuid
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

import numpy as np
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .dataset import IMAGE_SUFFIXES, SEED, images, rates
from .models import Inspection, InspectionRecipe, InspectionReview, ModelDeploymentEvent, ModelVersion, PlantProfile
from .validation_program import compute_industrial_metrics
from .vision import (
    PROTOCOL_V2,
    SUPPORTED_PROTOCOLS,
    Detector,
    InvalidImage,
    decision,
    digest,
    effective_threshold,
    fit,
    fit_v2,
    image_bytes,
    normalize_zones,
)

TAG_PATTERN = re.compile(r"^[A-Za-z0-9._-]{2,48}$")


class ValidationGateError(ValueError):
    """Raised when a model fails validation or deployment gating rules."""


def allowed_roots() -> list[Path]:
    roots = [
        settings.BASE_DIR.resolve(),
        settings.REPLAY_ROOT.resolve().parent,
        settings.MODEL_PATH.resolve().parent,
    ]
    unique: list[Path] = []
    for root in roots:
        if root not in unique:
            unique.append(root)
    return unique


def resolve_safe_path(raw: str | Path, *, must_exist: bool = True, expect_dir: bool = False) -> Path:
    text = str(raw).strip()
    if not text:
        raise ValueError("Path cannot be empty")
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = settings.BASE_DIR / candidate
    resolved = candidate.resolve()
    if not any(resolved == root or root in resolved.parents for root in allowed_roots()):
        raise ValueError("Path must stay inside the VisionLine workspace or configured data directories")
    if candidate.is_symlink():
        raise ValueError("Symbolic links are not allowed")
    if must_exist:
        if expect_dir and not resolved.is_dir():
            raise ValueError("Directory does not exist")
        if not expect_dir and not resolved.is_file():
            raise ValueError("File does not exist")
    return resolved


def source_verification_status(plant: PlantProfile) -> dict:
    """Honest verification status distinguishing recorded files from physical cameras."""
    if plant.source_type == PlantProfile.SourceType.DIRECTORY_REPLAY:
        try:
            root = resolve_safe_path(plant.source_uri, must_exist=True, expect_dir=True) if plant.source_uri else settings.REPLAY_ROOT.resolve()
            count = sum(
                1 for p in root.iterdir()
                if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_SUFFIXES
            )
            return {
                "verified": count > 0,
                "mode": "recorded_replay",
                "message": f"Verified local replay directory ({count} images)." if count else "Replay directory is empty.",
            }
        except (OSError, ValueError) as exc:
            return {"verified": False, "mode": "recorded_replay", "message": str(exc)}
    if plant.source_type in {PlantProfile.SourceType.STATIC_IMAGE, PlantProfile.SourceType.VIDEO_FILE}:
        return {
            "verified": False,
            "mode": "recorded_media",
            "message": "Configured as offline media source. Use directory replay for batch execution.",
        }
    return {
        "verified": False,
        "mode": "physical_camera_unverified",
        "message": (
            f"Source type '{plant.source_type}' requires physical camera commissioning and SDK driver verification. "
            "Not verified from recorded image files."
        ),
    }


def get_active_recipe() -> InspectionRecipe | None:
    return (
        InspectionRecipe.objects.filter(is_active=True, plant__is_active=True)
        .select_related("plant")
        .first()
    )


def get_deployed_model(recipe: InspectionRecipe | None) -> ModelVersion | None:
    if recipe is None:
        return None
    return (
        ModelVersion.objects.filter(
            recipe=recipe,
            status=ModelVersion.Status.DEPLOYED,
            validation_passed=True,
        )
        .order_by("-deployed_at", "-created_at")
        .first()
    )


@transaction.atomic
def ensure_default_plant_and_recipe() -> tuple[PlantProfile, InspectionRecipe]:
    """Create a default plant profile and recipe on first visit to /plant/ without disturbing legacy tests."""
    plant = PlantProfile.objects.filter(is_active=True).first() or PlantProfile.objects.first()
    if plant is None:
        plant = PlantProfile.objects.create(
            plant_name="Plant 01 — Edge QA",
            area_name="Final Packaging",
            line_name="Line A",
            station_name="Station 01",
            equipment_name="Optical Tunnel 01",
            camera_name="Replay Source Camera",
            source_type=PlantProfile.SourceType.DIRECTORY_REPLAY,
            source_uri="",
            camera_params={
                "resolution": "1280x960",
                "fps": 15,
                "exposure_us": 4000,
                "lighting": "Controlled LED ring",
            },
            is_active=True,
        )
    elif not plant.is_active:
        plant.is_active = True
        plant.save(update_fields=["is_active"])

    recipe = (
        InspectionRecipe.objects.filter(plant=plant, is_active=True).first()
        or InspectionRecipe.objects.filter(plant=plant).first()
    )
    if recipe is None:
        recipe = InspectionRecipe.objects.create(
            plant=plant,
            name="Default Surface Inspection",
            product_code="SKU-DEFAULT-01",
            inspection_type=InspectionRecipe.InspectionType.ANOMALY,
            zones=[],
            classes=["good", "defect"],
            risk_profile=InspectionRecipe.RiskProfile.BALANCED,
            plc_dry_run=True,
            output_config={"reject_action": "simulated_diverter", "plc_protocol": "dry_run_simulator"},
            is_active=True,
        )
    elif not recipe.is_active:
        recipe.is_active = True
        recipe.save(update_fields=["is_active"])
    return plant, recipe


@transaction.atomic
def activate_recipe(recipe_id) -> InspectionRecipe:
    recipe = InspectionRecipe.objects.select_related("plant").get(pk=recipe_id)
    PlantProfile.objects.exclude(pk=recipe.plant_id).filter(is_active=True).update(is_active=False)
    if not recipe.plant.is_active:
        recipe.plant.is_active = True
        recipe.plant.save(update_fields=["is_active", "updated_at"])
    InspectionRecipe.objects.exclude(pk=recipe.pk).filter(is_active=True).update(is_active=False)
    recipe.is_active = True
    recipe.save(update_fields=["is_active", "updated_at"])
    return recipe


@transaction.atomic
def duplicate_recipe(recipe_id, *, new_name: str | None = None, new_product_code: str | None = None) -> InspectionRecipe:
    source = InspectionRecipe.objects.select_related("plant").get(pk=recipe_id)
    copy_name = (new_name or f"{source.name} (Copy)").strip()[:100]
    copy_sku = (new_product_code or f"{source.product_code}-COPY").strip()[:64]
    return InspectionRecipe.objects.create(
        plant=source.plant,
        name=copy_name,
        product_code=copy_sku,
        inspection_type=source.inspection_type,
        zones=list(source.zones),
        classes=list(source.classes),
        risk_profile=source.risk_profile,
        threshold_override=source.threshold_override,
        plc_dry_run=True,
        output_config=dict(source.output_config),
        is_active=False,
    )


def _evaluate_split(
    detector: Detector,
    eval_groups: dict[str, list[Path]],
    known_hashes: set[str],
    *,
    zones: list[dict],
    risk_profile: str,
    threshold_override: float | None,
) -> dict:
    thresh = effective_threshold(detector.threshold, risk_profile=risk_profile, override=threshold_override)
    rows: list[dict] = []
    seen_eval: set[str] = set()
    for label, paths in eval_groups.items():
        for path in paths:
            started = time.perf_counter_ns()
            try:
                data = image_bytes(path)
                h = digest(data)
                if h in known_hashes:
                    raise ValidationGateError(f"Data leakage detected: validation image '{path.name}' overlaps training/calibration split")
                if h in seen_eval:
                    continue
                seen_eval.add(h)
                score = detector.score(data, zones=zones)
                elapsed = (time.perf_counter_ns() - started) / 1e6
            except (InvalidImage, OSError):
                score, elapsed = None, None
            res = decision(score, thresh)
            rows.append({"label": label, "score": score, "decision": res, "inference_ms": elapsed})

    overall = compute_industrial_metrics(rows, risk_profile=risk_profile)
    by_class = {
        label: rates([row for row in rows if row["label"] in ("good", label)])
        for label in eval_groups if label != "good"
    }
    return {
        **overall,
        "effective_threshold": thresh,
        "inference_ms_p50": overall["latency_p50_ms"],
        "inference_ms_p95": overall["latency_p95_ms"],
        "by_class": by_class,
    }


def train_and_validate_model(
    recipe: InspectionRecipe,
    dataset_dir: str | Path,
    *,
    protocol: str = PROTOCOL_V2,
    version_tag: str | None = None,
    min_f1: float = 0.60,
    min_recall: float = 0.50,
    max_fpr: float = 0.15,
    max_fnr: float = 1.0,
    artifact_root: Path | None = None,
) -> ModelVersion:
    """Train a station-specific model, enforce leakage checks and validation gate, and persist a versioned record."""
    if protocol not in SUPPORTED_PROTOCOLS:
        raise ValueError(f"Unsupported protocol: {protocol}")
    root = resolve_safe_path(dataset_dir, must_exist=True, expect_dir=True)
    train_good_dir = root / "train" / "good"
    if not train_good_dir.is_dir():
        raise ValueError("Dataset must contain a 'train/good' directory with normal images")

    good_paths = images(train_good_dir)
    cal_good_dir = root / "calibration" / "good"
    explicit_cal = images(cal_good_dir) if cal_good_dir.is_dir() else []

    if len(explicit_cal) >= 2:
        if len(good_paths) < 2:
            raise ValueError("At least 2 normal images are required in 'train/good' when 'calibration/good' is provided")
        trn_paths, cal_paths = list(good_paths), list(explicit_cal)
    else:
        if len(good_paths) < 4:
            raise ValueError("At least 4 normal images are required in 'train/good' (for train + calibration split)")
        shuffled = list(good_paths)
        random.Random(SEED).shuffle(shuffled)
        holdout = max(2, len(shuffled) // 5)
        cal_paths, trn_paths = shuffled[:holdout], shuffled[holdout:]

    known_hashes: set[str] = set()
    train_bytes: list[bytes] = []
    cal_bytes: list[bytes] = []
    for bucket, paths in ((train_bytes, trn_paths), (cal_bytes, cal_paths)):
        for p in paths:
            raw = image_bytes(p)
            h = digest(raw)
            if h in known_hashes:
                continue
            known_hashes.add(h)
            bucket.append(raw)

    if len(train_bytes) < 2 or len(cal_bytes) < 2:
        raise ValueError("Insufficient distinct normal images after SHA-256 deduplication")

    zones = normalize_zones(recipe.zones)
    tag = (version_tag or f"{'v2' if protocol == PROTOCOL_V2 else 'v1'}-{datetime.now(dt_timezone.utc).strftime('%Y%m%d%H%M%S')}").strip()
    if not TAG_PATTERN.match(tag):
        raise ValueError("Version tag must be 2-48 alphanumeric, dot, dash, or underscore characters")

    provenance = {
        "recipe_id": str(recipe.id),
        "product_code": recipe.product_code,
        "dataset_dir": str(root.relative_to(settings.BASE_DIR).as_posix()) if settings.BASE_DIR in root.parents else root.name,
        "seed": SEED,
        "train_count": len(train_bytes),
        "calibration_count": len(cal_bytes),
        "zone_count": len(zones),
    }

    if protocol == PROTOCOL_V2:
        artifact = fit_v2(train_bytes, cal_bytes, provenance, zones=zones)
    else:
        artifact = fit(train_bytes, cal_bytes, provenance)

    payload = (json.dumps(artifact, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    detector = Detector.from_bytes(payload)

    # Locate independent validation/test split (validation/ or val/ preferred, fallback to test/)
    if (root / "validation").is_dir():
        eval_root = root / "validation"
    elif (root / "val").is_dir():
        eval_root = root / "val"
    elif (root / "test").is_dir():
        eval_root = root / "test"
    else:
        eval_root = None
    eval_groups: dict[str, list[Path]] = {}
    if eval_root is not None:
        eval_groups = {
            sub.name: images(sub)
            for sub in sorted(eval_root.iterdir())
            if sub.is_dir() and images(sub)
        }

    gate_reasons: list[str] = []
    metrics: dict = {}
    has_good = "good" in eval_groups and len(eval_groups["good"]) > 0
    has_defect = any(k != "good" and len(v) > 0 for k, v in eval_groups.items())

    if not (has_good and has_defect):
        validation_passed = False
        gate_reasons.append("Independent validation split with 'good' and at least one defect class is required.")
    else:
        metrics = _evaluate_split(
            detector,
            eval_groups,
            known_hashes,
            zones=zones,
            risk_profile=recipe.risk_profile,
            threshold_override=recipe.threshold_override,
        )
        if metrics["f1"] < min_f1:
            gate_reasons.append(f"F1 {metrics['f1']:.3f} < required {min_f1:.3f}")
        if (metrics["recall"] or 0.0) < min_recall:
            gate_reasons.append(f"Recall {(metrics['recall'] or 0.0):.3f} < required {min_recall:.3f}")
        if (metrics["fpr"] or 0.0) > max_fpr:
            gate_reasons.append(f"FPR {(metrics['fpr'] or 0.0):.3f} > allowed {max_fpr:.3f}")
        if (metrics.get("fnr") or 0.0) > max_fnr:
            gate_reasons.append(f"FNR {(metrics.get('fnr') or 0.0):.3f} > allowed {max_fnr:.3f}")
        if (metrics.get("normal_errors", 0) + metrics.get("anomaly_errors", 0)) > 0:
            gate_reasons.append("Validation split produced processing errors.")
        validation_passed = len(gate_reasons) == 0

    # Compare against currently deployed model if present and validation split exists
    previous = get_deployed_model(recipe)
    comparison = {}
    if previous is not None and has_good and has_defect:
        try:
            prev_det = Detector.load(resolve_safe_path(previous.artifact_path, must_exist=True))
            prev_metrics = _evaluate_split(
                prev_det,
                eval_groups,
                known_hashes,
                zones=zones,
                risk_profile=recipe.risk_profile,
                threshold_override=recipe.threshold_override,
            )
            comparison = {
                "previous_version": previous.version_tag,
                "delta_f1": round(metrics["f1"] - prev_metrics["f1"], 4),
                "delta_recall": round((metrics["recall"] or 0.0) - (prev_metrics["recall"] or 0.0), 4),
                "delta_fpr": round((metrics["fpr"] or 0.0) - (prev_metrics["fpr"] or 0.0), 4),
            }
        except (OSError, ValueError):
            comparison = {"previous_version": previous.version_tag, "note": "Previous artifact unavailable for direct comparison"}

    base_out = artifact_root if artifact_root is not None else (settings.BASE_DIR / "artifacts" / "models")
    model_dir = base_out / str(recipe.id)
    model_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{tag}-{uuid.uuid4().hex[:6]}.json"
    out_path = model_dir / file_name
    out_path.write_bytes(payload)

    stored_path = (
        out_path.relative_to(settings.BASE_DIR).as_posix()
        if settings.BASE_DIR.resolve() in out_path.resolve().parents
        else str(out_path.resolve())
    )

    return ModelVersion.objects.create(
        recipe=recipe,
        version_tag=tag,
        protocol=protocol,
        artifact_path=stored_path,
        artifact_sha256=detector.version,
        dataset_manifest=provenance,
        training_config={
            "protocol": protocol,
            "zones": zones,
            "risk_profile": recipe.risk_profile,
            "threshold_override": recipe.threshold_override,
            "min_f1": min_f1,
            "min_recall": min_recall,
            "max_fpr": max_fpr,
            "max_fnr": max_fnr,
        },
        metrics={**metrics, "comparison_vs_active": comparison} if comparison else metrics,
        validation_passed=validation_passed,
        validation_gate={
            "passed": validation_passed,
            "min_f1": min_f1,
            "min_recall": min_recall,
            "max_fpr": max_fpr,
            "max_fnr": max_fnr,
            "reasons": gate_reasons,
        },
        status=ModelVersion.Status.VALIDATED if validation_passed else ModelVersion.Status.REJECTED,
        parent_version=previous,
    )


@transaction.atomic
def deploy_model_version(model_version_id, *, actor: str = "engineer", reason: str = "", is_rollback: bool = False) -> ModelVersion:
    mv = ModelVersion.objects.select_for_update().select_related("recipe", "recipe__plant").get(pk=model_version_id)
    if not mv.validation_passed:
        raise ValidationGateError("Cannot deploy a model version that has not passed the validation gate")
    # Verify artifact exists and checksum matches before activating
    artifact_file = resolve_safe_path(mv.artifact_path, must_exist=True)
    loaded = Detector.load(artifact_file)
    if loaded.version != mv.artifact_sha256:
        raise ValidationGateError("Model artifact SHA-256 mismatch; deployment blocked")

    previous = (
        ModelVersion.objects.filter(recipe=mv.recipe, status=ModelVersion.Status.DEPLOYED)
        .exclude(pk=mv.pk)
        .first()
    )
    ModelVersion.objects.filter(
        recipe=mv.recipe, status=ModelVersion.Status.DEPLOYED
    ).exclude(pk=mv.pk).update(status=ModelVersion.Status.ARCHIVED)

    mv.status = ModelVersion.Status.DEPLOYED
    mv.deployed_at = timezone.now()
    mv.save(update_fields=["status", "deployed_at"])

    ModelDeploymentEvent.objects.create(
        recipe=mv.recipe,
        model_version=mv,
        previous_version=previous,
        action=ModelDeploymentEvent.Action.ROLLED_BACK if is_rollback else ModelDeploymentEvent.Action.DEPLOYED,
        actor=str(actor or "engineer")[:60],
        reason=str(reason or ("Rollback to previous validated model." if is_rollback else "Activated validated model."))[:300],
        station_name=mv.recipe.plant.station_name,
    )
    return mv


@transaction.atomic
def rollback_model_version(recipe_id, target_version_id=None, *, actor: str = "engineer", reason: str = "") -> ModelVersion:
    recipe = InspectionRecipe.objects.get(pk=recipe_id)
    if target_version_id is not None:
        target = ModelVersion.objects.select_for_update().get(pk=target_version_id, recipe=recipe)
    else:
        target = (
            ModelVersion.objects.select_for_update()
            .filter(recipe=recipe, status=ModelVersion.Status.ARCHIVED, validation_passed=True)
            .order_by("-deployed_at", "-created_at")
            .first()
        )
        if target is None:
            raise ValidationGateError("No previous validated model version is available for rollback")
    return deploy_model_version(target.pk, actor=actor, reason=reason, is_rollback=True)


_DRIFT_CACHE: dict[tuple, dict] = {}


def compute_drift_summary(recipe: InspectionRecipe | None = None, *, window: int = 50) -> dict:
    """Compute lighting/contrast drift, false-reject rate, and borderline samples for human review."""
    qs = Inspection.objects.select_related("review").defer("preview").order_by("-created_at", "-id")
    if recipe is not None:
        qs = qs.filter(recipe=recipe)

    deployed = get_deployed_model(recipe)
    latest_id = qs.values_list("id", flat=True).first()
    review_count = InspectionReview.objects.filter(
        inspection__recipe=recipe
    ).count() if recipe is not None else InspectionReview.objects.count()
    cache_key = (str(recipe.id) if recipe else None, window, str(deployed.id) if deployed else None, str(latest_id), review_count)
    cached = _DRIFT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    recent = list(qs[:window])

    baseline: dict = {}
    if deployed is not None:
        try:
            from . import station

            det = station.get_detector(resolve_safe_path(deployed.artifact_path, must_exist=True))
            baseline = det.photometric_baseline or {}
        except (OSError, ValueError):
            baseline = {}

    lumas = [row.telemetry["mean_luma"] for row in recent if isinstance(row.telemetry, dict) and "mean_luma" in row.telemetry]
    contrasts = [row.telemetry["std_luma"] for row in recent if isinstance(row.telemetry, dict) and "std_luma" in row.telemetry]
    scores = [row.score for row in recent if row.score is not None]

    luma_mean = round(float(np.mean(lumas)), 4) if lumas else None
    contrast_mean = round(float(np.mean(contrasts)), 4) if contrasts else None
    luma_z = None
    contrast_z = None
    if luma_mean is not None and "luma_mean" in baseline and baseline.get("luma_std"):
        luma_z = round(abs(luma_mean - float(baseline["luma_mean"])) / max(float(baseline["luma_std"]), 0.02), 2)
    if contrast_mean is not None and "contrast_mean" in baseline and baseline.get("contrast_std"):
        contrast_z = round(abs(contrast_mean - float(baseline["contrast_mean"])) / max(float(baseline["contrast_std"]), 0.015), 2)

    reviewed_dispositions = [
        row.review.disposition
        for row in recent
        if hasattr(row, "review") and row.review is not None
    ]
    false_rejects = sum(d == InspectionReview.Disposition.FALSE_REJECT for d in reviewed_dispositions)
    confirmed_defects = sum(d == InspectionReview.Disposition.CONFIRMED_DEFECT for d in reviewed_dispositions)
    decided_reviews = false_rejects + confirmed_defects
    false_reject_rate = round(false_rejects / decided_reviews, 3) if decided_reviews else None

    fail_count = sum(row.decision == "FAIL" for row in recent)
    fail_rate = round(fail_count / len(recent), 3) if recent else 0.0

    borderline = []
    for row in recent:
        if row.score is not None and row.threshold and row.threshold > 0:
            rel_margin = abs(row.score - row.threshold) / row.threshold
            if rel_margin <= 0.15:
                borderline.append({
                    "id": str(row.id),
                    "part_id": row.part_id,
                    "decision": row.decision,
                    "score": round(row.score, 4),
                    "threshold": round(row.threshold, 4),
                    "margin_pct": round(rel_margin * 100.0, 1),
                    "reviewed": hasattr(row, "review") and row.review is not None,
                })
        if len(borderline) >= 10:
            break

    reasons: list[str] = []
    status = "healthy"
    if (luma_z is not None and luma_z >= 3.0) or (contrast_z is not None and contrast_z >= 3.0):
        status = "drift_detected"
        reasons.append("Significant illumination or contrast drift relative to training baseline.")
    elif (luma_z is not None and luma_z >= 2.0) or (contrast_z is not None and contrast_z >= 2.0):
        status = "warning"
        reasons.append("Moderate illumination or contrast shift detected.")

    if false_reject_rate is not None and false_reject_rate >= 0.40:
        status = "drift_detected"
        reasons.append(f"High operator false-reject rate ({false_reject_rate * 100:.0f}%).")
    elif false_reject_rate is not None and false_reject_rate >= 0.25 and status == "healthy":
        status = "warning"
        reasons.append(f"Elevated operator false-reject rate ({false_reject_rate * 100:.0f}%).")

    series = [
        {
            "part_id": row.part_id,
            "decision": row.decision,
            "score": round(row.score, 4) if row.score is not None else None,
            "threshold": round(row.threshold, 4) if row.threshold is not None else None,
            "mean_luma": row.telemetry.get("mean_luma") if isinstance(row.telemetry, dict) else None,
            "std_luma": row.telemetry.get("std_luma") if isinstance(row.telemetry, dict) else None,
            "latency_ms": round(row.latency_ms, 1) if row.latency_ms is not None else None,
        }
        for row in reversed(recent[:30])
    ]

    result = {
        "status": status,
        "window_size": len(recent),
        "fail_rate": fail_rate,
        "false_reject_rate": false_reject_rate,
        "reviewed_count": decided_reviews,
        "luma_mean": luma_mean,
        "contrast_mean": contrast_mean,
        "luma_z": luma_z,
        "contrast_z": contrast_z,
        "score_p50": round(float(np.percentile(scores, 50)), 4) if scores else None,
        "score_p95": round(float(np.percentile(scores, 95)), 4) if scores else None,
        "baseline": baseline,
        "reasons": reasons,
        "borderline_samples": borderline,
        "series": series,
        "auto_retrain_disabled": True,
    }
    if len(_DRIFT_CACHE) >= 32:
        _DRIFT_CACHE.clear()
    _DRIFT_CACHE[cache_key] = result
    return result
