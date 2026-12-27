"""Production & Quality Supervision Center analytics: shifts, Pareto, distribution shift, SKU/station benchmarks."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import timedelta

import numpy as np
from django.utils import timezone

from . import industrial_io, model_governance, plant_ops
from .models import (
    Inspection,
    InspectionRecipe,
    ModelVersion,
    OperatorCorrection,
    REVIEWABLE_DECISIONS,
)
from .validation_program import DATASET_LICENSE_POLICY, RISK_THRESHOLDS_SPEC


def _shift_for_hour(hour: int) -> str:
    if 6 <= hour < 14:
        return "morning"
    if 14 <= hour < 22:
        return "afternoon"
    return "night"


def _compute_distribution_shift(records: list[Inspection]) -> dict:
    """Detect shifts in defect/decision distribution between baseline and recent windows."""
    n = len(records)
    if n < 10:
        return {
            "status": "insufficient_data",
            "shift_detected": False,
            "psi": 0.0,
            "baseline_ng_rate": None,
            "recent_ng_rate": None,
            "delta_ng_pct": None,
            "message": "Collect at least 10 inspections to evaluate defect distribution stability.",
        }

    # Records arrive newest-first; split chronologically into baseline (older) and recent (newer)
    chrono = list(reversed(records))
    split_idx = n // 2
    baseline = chrono[:split_idx]
    recent = chrono[split_idx:]

    eps = 1e-4
    psi = 0.0
    for dec in ("PASS", "FAIL", "ERROR"):
        p_base = max(sum(r.decision == dec for r in baseline) / len(baseline), eps)
        p_rec = max(sum(r.decision == dec for r in recent) / len(recent), eps)
        psi += (p_rec - p_base) * math.log(p_rec / p_base)

    base_ng = sum(r.decision == "FAIL" for r in baseline) / len(baseline)
    rec_ng = sum(r.decision == "FAIL" for r in recent) / len(recent)
    delta_pp = round((rec_ng - base_ng) * 100.0, 1)

    if psi >= 0.25 or abs(delta_pp) >= 20.0:
        status = "shift_detected"
        msg = f"Significant defect distribution shift detected (PSI={psi:.3f}, NG delta {delta_pp:+.1f} pp)."
    elif psi >= 0.10 or abs(delta_pp) >= 10.0:
        status = "watch"
        msg = f"Moderate distribution movement observed (PSI={psi:.3f}, NG delta {delta_pp:+.1f} pp)."
    else:
        status = "stable"
        msg = f"Defect distribution stable across window (PSI={psi:.3f}, NG delta {delta_pp:+.1f} pp)."

    return {
        "status": status,
        "shift_detected": status == "shift_detected",
        "psi": round(psi, 4),
        "baseline_window": len(baseline),
        "recent_window": len(recent),
        "baseline_ng_rate": round(base_ng, 4),
        "recent_ng_rate": round(rec_ng, 4),
        "delta_ng_pct": delta_pp,
        "message": msg,
    }


def build_operations_summary(*, hours: int = 168, max_rows: int = 1000) -> dict:
    """Aggregate live production, quality, Pareto, shift, SKU, station, and model metrics."""
    now = timezone.now()
    since = now - timedelta(hours=max(1, min(hours, 24 * 90)))

    qs = (
        Inspection.objects.filter(created_at__gte=since)
        .select_related("recipe", "recipe__plant", "model_version_record", "review")
        .prefetch_related("corrections")
        .defer("preview")
        .order_by("-created_at", "-id")
    )
    records = list(qs[:max_rows])
    total = len(records)

    ok_n = sum(r.decision == "PASS" for r in records)
    ng_n = sum(r.decision == "FAIL" for r in records)
    err_n = sum(r.decision == "ERROR" for r in records)

    latencies = [float(r.latency_ms) for r in records if r.latency_ms is not None]
    inferences = [float(r.inference_ms) for r in records if r.inference_ms is not None]
    lat_p50 = round(float(np.percentile(latencies, 50)), 2) if latencies else None
    lat_p95 = round(float(np.percentile(latencies, 95)), 2) if latencies else None
    inf_p95 = round(float(np.percentile(inferences, 95)), 2) if inferences else None

    throughput_ppm = None
    if total >= 2:
        span_sec = max((records[0].created_at - records[-1].created_at).total_seconds(), 1.0)
        throughput_ppm = round((total / span_sec) * 60.0, 2)
    elif inferences and sum(inferences) > 0:
        throughput_ppm = round((len(inferences) / (sum(inferences) / 1000.0)) * 60.0, 2)

    availability = round(((total - err_n) / total) * 100.0, 2) if total else 100.0
    yield_pct = round((ok_n / (ok_n + ng_n)) * 100.0, 2) if (ok_n + ng_n) else None

    # 1. Inspections by shift
    shift_buckets = {
        "morning": {"shift": "morning", "label": "Morning (06:00-14:00)", "total": 0, "ok": 0, "ng": 0, "error": 0},
        "afternoon": {"shift": "afternoon", "label": "Afternoon (14:00-22:00)", "total": 0, "ok": 0, "ng": 0, "error": 0},
        "night": {"shift": "night", "label": "Night (22:00-06:00)", "total": 0, "ok": 0, "ng": 0, "error": 0},
    }
    for r in records:
        local_dt = timezone.localtime(r.created_at)
        b = shift_buckets[_shift_for_hour(local_dt.hour)]
        b["total"] += 1
        if r.decision == "PASS":
            b["ok"] += 1
        elif r.decision == "FAIL":
            b["ng"] += 1
        else:
            b["error"] += 1
    shifts = []
    for key in ("morning", "afternoon", "night"):
        b = shift_buckets[key]
        decided = b["ok"] + b["ng"]
        b["yield_pct"] = round((b["ok"] / decided) * 100.0, 1) if decided else None
        shifts.append(b)

    # 2. Defect types & Pareto analysis
    defect_counts: Counter[str] = Counter()
    camera_errors: Counter[str] = Counter()
    for r in records:
        if r.decision == "ERROR":
            err_code = r.error or "unknown_error"
            camera_errors[err_code] += 1
            defect_counts[f"error:{err_code}"] += 1
            continue
        if r.decision == "FAIL":
            corrs = list(r.corrections.all())
            if corrs:
                defect_counts[corrs[0].corrected_label] += 1
            elif hasattr(r, "review") and r.review is not None:
                defect_counts[r.review.disposition] += 1
            else:
                defect_counts["unclassified_anomaly"] += 1

    total_defects = sum(defect_counts.values())
    pareto: list[dict] = []
    cum = 0
    for category, cnt in defect_counts.most_common(12):
        cum += cnt
        pareto.append({
            "category": category,
            "count": cnt,
            "share_pct": round((cnt / total_defects) * 100.0, 1) if total_defects else 0.0,
            "cumulative_pct": round((cum / total_defects) * 100.0, 1) if total_defects else 0.0,
        })

    # 3. Trends (up to 12 chronological buckets)
    trends: list[dict] = []
    if records:
        chrono = list(reversed(records))
        bucket_count = min(12, max(1, len(chrono)))
        chunk_size = max(1, math.ceil(len(chrono) / bucket_count))
        for idx in range(0, len(chrono), chunk_size):
            chunk = chrono[idx:idx + chunk_size]
            c_ok = sum(x.decision == "PASS" for x in chunk)
            c_ng = sum(x.decision == "FAIL" for x in chunk)
            c_err = sum(x.decision == "ERROR" for x in chunk)
            c_lat = [float(x.latency_ms) for x in chunk if x.latency_ms is not None]
            trends.append({
                "label": timezone.localtime(chunk[-1].created_at).strftime("%H:%M"),
                "total": len(chunk),
                "ok": c_ok,
                "ng": c_ng,
                "error": c_err,
                "ng_rate_pct": round((c_ng / len(chunk)) * 100.0, 1),
                "avg_latency_ms": round(float(np.mean(c_lat)), 1) if c_lat else 0.0,
            })

    # 4. Performance by SKU
    sku_groups: dict[str, list[Inspection]] = defaultdict(list)
    for r in records:
        sku = r.recipe.product_code if r.recipe else "DEFAULT-ENV"
        sku_groups[sku].append(r)

    by_sku: list[dict] = []
    for sku, items in sorted(sku_groups.items()):
        s_ok = sum(x.decision == "PASS" for x in items)
        s_ng = sum(x.decision == "FAIL" for x in items)
        s_err = sum(x.decision == "ERROR" for x in items)
        s_lat = [float(x.latency_ms) for x in items if x.latency_ms is not None]
        s_scores = [float(x.score) for x in items if x.score is not None]
        active_recipe = items[0].recipe
        by_sku.append({
            "sku": sku,
            "recipe_name": active_recipe.name if active_recipe else "Default baseline",
            "risk_profile": active_recipe.risk_profile if active_recipe else "balanced",
            "total": len(items),
            "ok": s_ok,
            "ng": s_ng,
            "error": s_err,
            "yield_pct": round((s_ok / (s_ok + s_ng)) * 100.0, 1) if (s_ok + s_ng) else None,
            "latency_p50_ms": round(float(np.percentile(s_lat, 50)), 2) if s_lat else None,
            "latency_p95_ms": round(float(np.percentile(s_lat, 95)), 2) if s_lat else None,
            "mean_score": round(float(np.mean(s_scores)), 4) if s_scores else None,
        })

    # 5. Station comparison
    station_groups: dict[str, list[Inspection]] = defaultdict(list)
    for r in records:
        if r.recipe and r.recipe.plant:
            key = f"{r.recipe.plant.plant_name} / {r.recipe.plant.line_name} / {r.recipe.plant.station_name}"
        else:
            key = "Local Station (Default)"
        station_groups[key].append(r)

    by_station: list[dict] = []
    for st_name, items in sorted(station_groups.items()):
        st_ok = sum(x.decision == "PASS" for x in items)
        st_ng = sum(x.decision == "FAIL" for x in items)
        st_err = sum(x.decision == "ERROR" for x in items)
        st_lat = [float(x.latency_ms) for x in items if x.latency_ms is not None]
        by_station.append({
            "station": st_name,
            "total": len(items),
            "ok": st_ok,
            "ng": st_ng,
            "error": st_err,
            "availability_pct": round(((len(items) - st_err) / len(items)) * 100.0, 1) if items else 100.0,
            "yield_pct": round((st_ok / (st_ok + st_ng)) * 100.0, 1) if (st_ok + st_ng) else None,
            "latency_p95_ms": round(float(np.percentile(st_lat, 95)), 2) if st_lat else None,
        })

    # 6. Active models & industrial metrics (Objective 7)
    active_models = []
    for rec in InspectionRecipe.objects.select_related("plant").all()[:20]:
        mv = plant_ops.get_deployed_model(rec)
        latest_val = (
            mv
            or ModelVersion.objects.filter(recipe=rec, validation_passed=True).order_by("-created_at").first()
        )
        m = latest_val.metrics if (latest_val and isinstance(latest_val.metrics, dict)) else {}
        conf = m.get("confusion") if isinstance(m.get("confusion"), dict) else {}
        active_models.append({
            "recipe_id": str(rec.id),
            "recipe_name": rec.name,
            "product_code": rec.product_code,
            "station_name": rec.plant.station_name,
            "is_active_recipe": rec.is_active,
            "risk_profile": rec.risk_profile,
            "version_tag": latest_val.version_tag if latest_val else "default-env",
            "status": latest_val.status if latest_val else "baseline",
            "protocol": latest_val.protocol if latest_val else "v1",
            "auroc": m.get("auroc"),
            "precision": m.get("precision"),
            "recall": m.get("recall"),
            "f1": m.get("f1"),
            "fpr": m.get("fpr"),
            "fnr": m.get("fnr"),
            "false_rejects": m.get("false_rejects", conf.get("fp")),
            "false_accepts": m.get("false_accepts", conf.get("fn")),
            "latency_p50_ms": m.get("inference_ms_p50", m.get("latency_p50_ms")),
            "latency_p95_ms": m.get("inference_ms_p95", m.get("latency_p95_ms")),
            "throughput_fps": m.get("throughput_fps"),
            "availability": m.get("availability"),
            "by_condition": m.get("by_condition", {}),
        })

    open_review_queue = Inspection.objects.filter(
        decision__in=REVIEWABLE_DECISIONS, review__isnull=True
    ).count()
    pending_corrections = OperatorCorrection.objects.filter(
        approval_status=OperatorCorrection.ApprovalStatus.PENDING
    ).count()
    retraining = model_governance.evaluate_retraining_recommendation()
    shift_check = _compute_distribution_shift(records)

    return {
        "window_hours": hours,
        "generated_at": now.isoformat(),
        "kpis": {
            "total_inspections": total,
            "ok": ok_n,
            "ng": ng_n,
            "errors": err_n,
            "yield_pct": yield_pct,
            "availability_pct": availability,
            "latency_p50_ms": lat_p50,
            "latency_p95_ms": lat_p95,
            "inference_p95_ms": inf_p95,
            "throughput_ppm": throughput_ppm,
            "open_review_queue": open_review_queue,
            "pending_corrections": pending_corrections,
        },
        "shifts": shifts,
        "pareto": pareto,
        "distribution_shift": shift_check,
        "trends": trends,
        "by_sku": by_sku,
        "by_station": by_station,
        "camera_errors": [{"error": k, "count": v} for k, v in camera_errors.most_common()],
        "active_models": active_models,
        "retraining_recommendation": retraining,
        "risk_thresholds": RISK_THRESHOLDS_SPEC,
        "dataset_licenses": DATASET_LICENSE_POLICY,
        "industrial_io": industrial_io.industrial_overview(),
    }
