"""Industrial model lifecycle governance: approval, comparison, deployment history, and retraining advisories."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone

from . import plant_ops
from .models import Inspection, InspectionRecipe, ModelDeploymentEvent, ModelVersion


@transaction.atomic
def approve_model_version(model_version_id, *, approver: str, note: str = "") -> ModelVersion:
    """Record explicit QA/engineering approval for a validated model before deployment."""
    actor = str(approver or "").strip()
    if not actor or len(actor) > 60 or not actor.isprintable():
        raise ValueError("Approver name or initials required")
    mv = (
        ModelVersion.objects.select_for_update()
        .select_related("recipe", "recipe__plant")
        .get(pk=model_version_id)
    )
    if not mv.validation_passed:
        raise plant_ops.ValidationGateError(
            "Cannot approve a model version that failed the validation gate."
        )
    if mv.status == ModelVersion.Status.DEPLOYED:
        return mv

    mv.status = ModelVersion.Status.APPROVED
    mv.approved_by = actor
    mv.approved_at = timezone.now()
    mv.approval_note = str(note or "").strip()[:300]
    mv.save(update_fields=["status", "approved_by", "approved_at", "approval_note"])

    ModelDeploymentEvent.objects.create(
        recipe=mv.recipe,
        model_version=mv,
        previous_version=plant_ops.get_deployed_model(mv.recipe),
        action=ModelDeploymentEvent.Action.APPROVED,
        actor=actor,
        reason=mv.approval_note or "Passed independent validation gate and QA review.",
        station_name=mv.recipe.plant.station_name,
    )
    return mv


def compare_models(
    *,
    recipe_id=None,
    product_code: str | None = None,
    limit: int = 30,
) -> dict:
    """Compare trained models by recipe, by SKU (product_code), and summarize results per station."""
    qs = ModelVersion.objects.select_related("recipe", "recipe__plant").order_by("-created_at", "-id")
    if recipe_id is not None:
        qs = qs.filter(recipe_id=recipe_id)
    if product_code:
        qs = qs.filter(recipe__product_code__iexact=product_code.strip())

    versions = list(qs[:limit])
    version_ids = [mv.id for mv in versions]

    live_stats_map: dict[str, dict] = {}
    if version_ids:
        agg_rows = (
            Inspection.objects.filter(model_version_record_id__in=version_ids)
            .values("model_version_record_id")
            .annotate(
                total=Count("id"),
                pass_n=Count("id", filter=Q(decision="PASS")),
                fail_n=Count("id", filter=Q(decision="FAIL")),
                err_n=Count("id", filter=Q(decision="ERROR")),
                avg_inf_ms=Avg("inference_ms"),
            )
        )
        for row in agg_rows:
            total = row["total"] or 0
            live_stats_map[str(row["model_version_record_id"])] = {
                "inspections": total,
                "pass": row["pass_n"],
                "fail": row["fail_n"],
                "error": row["err_n"],
                "fail_rate": round(row["fail_n"] / total, 4) if total else None,
                "avg_inference_ms": round(float(row["avg_inf_ms"]), 2) if row["avg_inf_ms"] is not None else None,
            }

    rows = []
    for mv in versions:
        m = mv.metrics if isinstance(mv.metrics, dict) else {}
        conf = m.get("confusion") if isinstance(m.get("confusion"), dict) else {}
        rows.append({
            "id": str(mv.id),
            "version_tag": mv.version_tag,
            "protocol": mv.protocol,
            "status": mv.status,
            "validation_passed": mv.validation_passed,
            "approved_by": mv.approved_by,
            "approved_at": mv.approved_at.isoformat() if mv.approved_at else None,
            "deployed_at": mv.deployed_at.isoformat() if mv.deployed_at else None,
            "created_at": mv.created_at.isoformat(),
            "recipe_id": str(mv.recipe_id),
            "recipe_name": mv.recipe.name,
            "product_code": mv.recipe.product_code,
            "station_name": mv.recipe.plant.station_name,
            "plant_name": mv.recipe.plant.plant_name,
            "artifact_sha256": mv.artifact_sha256,
            "dataset_manifest": mv.dataset_manifest,
            "training_config": mv.training_config,
            "metrics": {
                "auroc": m.get("auroc"),
                "precision": m.get("precision"),
                "recall": m.get("recall"),
                "f1": m.get("f1"),
                "fpr": m.get("fpr"),
                "fnr": m.get("fnr"),
                "false_rejects": m.get("false_rejects", conf.get("fp")),
                "false_accepts": m.get("false_accepts", conf.get("fn")),
                "inference_ms_p50": m.get("inference_ms_p50", m.get("latency_p50_ms")),
                "inference_ms_p95": m.get("inference_ms_p95", m.get("latency_p95_ms")),
            },
            "live_production": live_stats_map.get(str(mv.id), {
                "inspections": 0, "pass": 0, "fail": 0, "error": 0, "fail_rate": None, "avg_inference_ms": None
            }),
        })

    # Deployment history
    hist_qs = ModelDeploymentEvent.objects.select_related(
        "recipe", "model_version", "previous_version"
    ).order_by("-created_at")
    if recipe_id is not None:
        hist_qs = hist_qs.filter(recipe_id=recipe_id)
    if product_code:
        hist_qs = hist_qs.filter(recipe__product_code__iexact=product_code.strip())
    history = [
        {
            "id": str(ev.id),
            "action": ev.action,
            "actor": ev.actor,
            "reason": ev.reason,
            "station_name": ev.station_name,
            "recipe_name": ev.recipe.name,
            "product_code": ev.recipe.product_code,
            "version_tag": ev.model_version.version_tag,
            "previous_version_tag": ev.previous_version.version_tag if ev.previous_version else None,
            "created_at": ev.created_at.isoformat(),
        }
        for ev in hist_qs[:25]
    ]

    # Station results summary
    station_rows = (
        Inspection.objects.filter(recipe__isnull=False)
        .values("recipe__plant__plant_name", "recipe__plant__line_name", "recipe__plant__station_name")
        .annotate(
            total=Count("id"),
            pass_n=Count("id", filter=Q(decision="PASS")),
            fail_n=Count("id", filter=Q(decision="FAIL")),
            err_n=Count("id", filter=Q(decision="ERROR")),
            avg_latency_ms=Avg("latency_ms"),
        )
        .order_by("recipe__plant__plant_name", "recipe__plant__station_name")
    )
    by_station = [
        {
            "plant": r["recipe__plant__plant_name"],
            "line": r["recipe__plant__line_name"],
            "station": r["recipe__plant__station_name"],
            "total": r["total"],
            "pass": r["pass_n"],
            "fail": r["fail_n"],
            "error": r["err_n"],
            "yield_rate": round(r["pass_n"] / r["total"], 4) if r["total"] else None,
            "avg_latency_ms": round(float(r["avg_latency_ms"]), 2) if r["avg_latency_ms"] is not None else None,
        }
        for r in station_rows
    ]

    return {
        "models": rows,
        "deployment_history": history,
        "by_station": by_station,
    }


def evaluate_retraining_recommendation(recipe: InspectionRecipe | None = None) -> dict:
    """Emit structured retraining recommendations ONLY when demonstrable degradation exists.

    Automatic retraining remains strictly disabled; human dataset curation and gate validation are required.
    """
    active = recipe or plant_ops.get_active_recipe()
    drift = plant_ops.compute_drift_summary(active, window=50)
    evidence: list[str] = []
    urgency = "none"

    luma_z = drift.get("luma_z")
    contrast_z = drift.get("contrast_z")
    fpr = drift.get("false_reject_rate")
    fail_rate = drift.get("fail_rate") or 0.0
    window_size = drift.get("window_size") or 0

    if luma_z is not None and luma_z >= 3.0:
        evidence.append(f"Luminance shifted {luma_z:.2f} sigma from training baseline.")
        urgency = "recommended"
    elif luma_z is not None and luma_z >= 2.0:
        evidence.append(f"Moderate luminance shift ({luma_z:.2f} sigma) observed.")
        urgency = "monitor"

    if contrast_z is not None and contrast_z >= 3.0:
        evidence.append(f"Contrast shifted {contrast_z:.2f} sigma from training baseline.")
        urgency = "recommended"

    if fpr is not None and fpr >= 0.35 and (drift.get("reviewed_count") or 0) >= 3:
        evidence.append(
            f"Operator-confirmed false reject rate reached {fpr * 100:.1f}% across {drift['reviewed_count']} reviews."
        )
        urgency = "urgent"
    elif fpr is not None and fpr >= 0.20 and (drift.get("reviewed_count") or 0) >= 3:
        evidence.append(f"Elevated operator false reject rate ({fpr * 100:.1f}%).")
        if urgency == "none":
            urgency = "monitor"

    if window_size >= 15 and fail_rate >= 0.65:
        evidence.append(f"Sustained reject rate of {fail_rate * 100:.1f}% over last {window_size} captures.")
        if urgency in {"none", "monitor"}:
            urgency = "recommended"

    recommended = urgency in {"recommended", "urgent"}
    if not evidence:
        summary = "Model operating within calibrated photometric and quality bounds. No retraining needed."
    elif recommended:
        summary = (
            "Demonstrable performance or photometric degradation detected. "
            "Curate approved samples in Dataset Studio, run independent validation gate, and review before deploying."
        )
    else:
        summary = "Early drift signals detected. Continue monitoring and inspect borderline samples."

    return {
        "recommended": recommended,
        "urgency": urgency,
        "summary": summary,
        "evidence": evidence,
        "auto_retrain_disabled": True,
        "recipe_id": str(active.id) if active else None,
        "recipe_name": active.name if active else None,
    }
