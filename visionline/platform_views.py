"""Views and REST APIs for Dataset Studio, Model Governance, Industrial IO (OPC 40100-1 / MQTT), and Operations Center."""
from __future__ import annotations

import json
import uuid

from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from . import (
    camera_adapters,
    dataset_studio,
    industrial_io,
    model_governance,
    plant_ops,
    quality_analytics,
    validation_program,
)
from .models import (
    DatasetCollection,
    DatasetSample,
    Inspection,
    InspectionRecipe,
    ModelVersion,
    OperatorCorrection,
    PlantProfile,
)
from .vision import MAX_BYTES, InvalidImage


def _json_body(request) -> dict:
    if request.content_type != "application/json":
        raise ValueError("Expected application/json")
    payload = json.loads(request.body or b"{}")
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return payload


def _serialize_collection(col: DatasetCollection) -> dict:
    samples = list(col.samples.all()[:200])
    split_counts = {s: 0 for s in ("train", "calibration", "validation", "test")}
    dup_count = 0
    for smp in samples:
        if smp.split in split_counts:
            split_counts[smp.split] += 1
        if smp.duplicate_of:
            dup_count += 1
    return {
        "id": str(col.id),
        "name": col.name,
        "product_code": col.product_code,
        "version_tag": col.version_tag,
        "license_name": col.license_name,
        "commercial_allowed": col.commercial_allowed,
        "categories": col.categories or ["good"],
        "provenance": col.provenance or {},
        "sample_count": len(samples),
        "split_counts": split_counts,
        "duplicate_count": dup_count,
        "training_dir": dataset_studio.collection_training_path(col),
        "updated_at": col.updated_at.isoformat(),
    }


def _serialize_sample(s: DatasetSample) -> dict:
    return {
        "id": str(s.id),
        "collection_id": str(s.collection_id),
        "filename": s.filename,
        "split": s.split,
        "label": s.label,
        "is_anomalous": s.is_anomalous,
        "regions": s.regions or [],
        "capture_conditions": s.capture_conditions or {},
        "image_sha256": s.image_sha256,
        "perceptual_hash": s.perceptual_hash,
        "duplicate_of": s.duplicate_of,
        "source_origin": s.source_origin,
        "image_url": f"/api/v1/datasets/samples/{s.id}/image/",
        "created_at": s.created_at.isoformat(),
    }


def _serialize_correction(c: OperatorCorrection) -> dict:
    return {
        "id": str(c.id),
        "inspection_id": str(c.inspection_id),
        "part_id": c.inspection.part_id,
        "operator_name": c.operator_name,
        "machine_decision": c.machine_decision,
        "corrected_label": c.corrected_label,
        "is_anomalous": c.is_anomalous,
        "regions": c.regions or [],
        "rationale": c.rationale,
        "approval_status": c.approval_status,
        "reviewed_by": c.reviewed_by,
        "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None,
        "review_note": c.review_note,
        "promoted_sample_id": str(c.promoted_sample_id) if c.promoted_sample_id else None,
        "created_at": c.created_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# Camera Commissioning APIs (Objective 2)
# ---------------------------------------------------------------------------

@require_GET
def plant_devices_discover(request):
    return JsonResponse(camera_adapters.discover_local_devices())


@require_POST
def plant_camera_probe(request, key):
    plant = get_object_or_404(PlantProfile, pk=key)
    adapter = camera_adapters.get_camera_adapter(plant)
    probe = adapter.probe()
    state = dict(plant.commissioning_state or {})
    state["last_probe"] = probe
    plant.commissioning_state = state
    plant.save(update_fields=["commissioning_state", "updated_at"])
    checklist = camera_adapters.build_commissioning_checklist(plant)
    return JsonResponse({"plant_id": str(plant.id), "probe": probe, "commissioning": checklist})


@require_POST
def plant_camera_test_capture(request, key):
    plant = get_object_or_404(PlantProfile, pk=key)
    adapter = camera_adapters.get_camera_adapter(plant)
    raw, result = adapter.test_capture()
    preview_url = None
    if result.get("captured") and result.get("quality"):
        state = dict(plant.commissioning_state or {})
        state["last_quality"] = result["quality"]
        state["last_capture_file"] = result.get("source_file", "")
        if raw:
            state["last_capture_preview_path"] = camera_adapters.save_test_capture_preview(plant, raw)
            preview_url = f"/api/v1/plant/profiles/{plant.id}/test-capture/image/"
        plant.commissioning_state = state
        plant.save(update_fields=["commissioning_state", "updated_at"])
    checklist = camera_adapters.build_commissioning_checklist(plant)
    status_code = 200 if result.get("captured") else 409
    return JsonResponse(
        {
            "plant_id": str(plant.id),
            "capture": result,
            "preview_url": preview_url,
            "commissioning": checklist,
        },
        status=status_code,
    )


@require_GET
def plant_camera_test_capture_image(request, key):
    plant = get_object_or_404(PlantProfile, pk=key)
    state = plant.commissioning_state if isinstance(plant.commissioning_state, dict) else {}
    rel = state.get("last_capture_preview_path")
    if not rel:
        return HttpResponse(status=404)
    try:
        path = plant_ops.resolve_safe_path(rel, must_exist=True, expect_dir=False)
        resp = HttpResponse(path.read_bytes(), content_type="image/png")
        resp["Cache-Control"] = "private, no-store"
        return resp
    except (OSError, ValueError):
        return HttpResponse(status=404)


# ---------------------------------------------------------------------------
# Dataset Studio & Operator Corrections (Objective 3)
# ---------------------------------------------------------------------------

@ensure_csrf_cookie
@require_GET
def dataset_studio_page(request):
    dataset_studio.ensure_default_collection()
    return render(request, "dataset_studio.html", {"nav_active": "datasets"})


@require_GET
def datasets_overview(request):
    default_col = dataset_studio.ensure_default_collection()
    collections = list(DatasetCollection.objects.prefetch_related("samples").all()[:30])
    active_id = request.GET.get("collection_id")
    active = next((c for c in collections if str(c.id) == active_id), default_col)
    samples = list(DatasetSample.objects.filter(collection=active).order_by("-created_at")[:100])
    corrections = list(
        OperatorCorrection.objects.select_related("inspection").order_by("-created_at")[:50]
    )
    recent_inspections = [
        {"id": str(i.id), "part_id": i.part_id, "decision": i.decision}
        for i in Inspection.objects.defer("preview").order_by("-created_at")[:25]
    ]
    return JsonResponse({
        "active_collection_id": str(active.id),
        "collections": [_serialize_collection(c) for c in collections],
        "samples": [_serialize_sample(s) for s in samples],
        "corrections": [_serialize_correction(c) for c in corrections],
        "recent_inspections": recent_inspections,
        "auto_retrain_disabled": True,
    })


@require_POST
def dataset_create(request):
    try:
        data = _json_body(request)
        name = str(data.get("name") or "").strip()
        sku = str(data.get("product_code") or "").strip()
        if not name or not sku:
            raise ValueError("name and product_code are required")
        cats = data.get("categories")
        if isinstance(cats, str):
            cats = [c.strip() for c in cats.split(",") if c.strip()]
        col = dataset_studio.create_collection(
            name=name,
            product_code=sku,
            version_tag=str(data.get("version_tag") or "v1.0"),
            license_name=str(data.get("license_name") or "Internal / Authorized Plant Data"),
            commercial_allowed=bool(data.get("commercial_allowed", True)),
            categories=cats if isinstance(cats, list) else None,
            provenance=data.get("provenance") if isinstance(data.get("provenance"), dict) else {},
        )
        return JsonResponse(_serialize_collection(col), status=201)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def dataset_upload_sample(request, key):
    col = get_object_or_404(DatasetCollection, pk=key)
    uploaded = request.FILES.get("image")
    if uploaded is None:
        return JsonResponse({"error": "Image file is required."}, status=400)
    if uploaded.size <= 0 or uploaded.size > MAX_BYTES:
        return JsonResponse({"error": "Image must be between 1 byte and 8 MiB."}, status=413)
    raw = uploaded.read(MAX_BYTES + 1)
    split = (request.POST.get("split") or "train").strip().lower()
    label = (request.POST.get("label") or "good").strip().lower()
    conditions_raw = request.POST.get("capture_conditions") or "{}"
    regions_raw = request.POST.get("regions") or "[]"
    try:
        conditions = json.loads(conditions_raw) if conditions_raw.strip() else {}
        regions = json.loads(regions_raw) if regions_raw.strip() else []
        sample, dup_info = dataset_studio.ingest_sample(
            col,
            raw,
            filename=uploaded.name or "capture.png",
            split=split,
            label=label,
            regions=regions,
            capture_conditions=conditions,
            source_origin=(request.POST.get("source_origin") or "dataset_studio_upload")[:120],
        )
        return JsonResponse({"sample": _serialize_sample(sample), "duplicate_check": dup_info}, status=201)
    except (InvalidImage, ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def dataset_sample_annotate(request, key):
    sample = get_object_or_404(DatasetSample.objects.select_related("collection"), pk=key)
    try:
        data = _json_body(request)
        updated = dataset_studio.update_sample_annotation(
            sample,
            label=data.get("label"),
            split=data.get("split"),
            regions=data.get("regions"),
            capture_conditions=data.get("capture_conditions"),
        )
        return JsonResponse(_serialize_sample(updated))
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_GET
def dataset_sample_image(request, key):
    sample = get_object_or_404(DatasetSample, pk=key)
    try:
        path = plant_ops.resolve_safe_path(sample.storage_path, must_exist=True, expect_dir=False)
        resp = HttpResponse(path.read_bytes(), content_type="image/png")
        resp["Cache-Control"] = "private, max-age=3600"
        return resp
    except (OSError, ValueError):
        return HttpResponse(status=404)


@require_GET
def dataset_export(request, key):
    col = get_object_or_404(DatasetCollection, pk=key)
    archive, manifest = dataset_studio.export_collection_zip(col)
    safe_name = "".join(c if c.isalnum() or c in "-_." else "-" for c in f"{col.product_code}-{col.version_tag}")
    resp = HttpResponse(archive, content_type="application/zip")
    resp["Content-Disposition"] = f'attachment; filename="visionline-dataset-{safe_name}.zip"'
    resp["X-Dataset-SHA256"] = manifest["archive_sha256"]
    return resp


@require_POST
def dataset_import_directory(request, key):
    col = get_object_or_404(DatasetCollection, pk=key)
    try:
        data = _json_body(request)
        directory = str(data.get("directory") or "").strip()
        split = str(data.get("split") or "train").strip().lower()
        label = str(data.get("label") or "good").strip().lower()
        result = dataset_studio.import_directory_into_collection(
            col,
            directory,
            split=split,
            label=label,
            capture_conditions=data.get("capture_conditions") if isinstance(data.get("capture_conditions"), dict) else None,
        )
        return JsonResponse(result, status=200)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def dataset_add_category(request, key):
    col = get_object_or_404(DatasetCollection, pk=key)
    try:
        data = _json_body(request)
        cats = dataset_studio.add_collection_category(col, str(data.get("category") or ""))
        return JsonResponse({"id": str(col.id), "categories": cats})
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def dataset_bump_version(request, key):
    col = get_object_or_404(DatasetCollection, pk=key)
    try:
        data = _json_body(request) if request.body else {}
        updated = dataset_studio.bump_collection_version(
            col,
            new_version_tag=data.get("version_tag"),
            note=str(data.get("note") or ""),
        )
        return JsonResponse(_serialize_collection(updated))
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def correction_create(request):
    try:
        data = _json_body(request)
        insp_id = uuid.UUID(str(data.get("inspection_id")))
        insp = get_object_or_404(Inspection, pk=insp_id)
        corr = dataset_studio.submit_operator_correction(
            insp,
            operator_name=data.get("operator_name", ""),
            corrected_label=data.get("corrected_label", ""),
            rationale=data.get("rationale", ""),
            regions=data.get("regions"),
        )
        return JsonResponse(_serialize_correction(corr), status=201)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def correction_review(request, key):
    try:
        data = _json_body(request)
        approve = bool(data.get("approve"))
        reviewer = str(data.get("reviewer") or "")
        review_note = str(data.get("review_note") or "")
        col_id = data.get("collection_id")
        target_col = get_object_or_404(DatasetCollection, pk=uuid.UUID(str(col_id))) if col_id else None
        target_split = str(data.get("target_split") or "validation")
        corr = dataset_studio.review_operator_correction(
            key,
            approve=approve,
            reviewer=reviewer,
            review_note=review_note,
            target_collection=target_col,
            target_split=target_split,
        )
        return JsonResponse(_serialize_correction(corr))
    except OperatorCorrection.DoesNotExist:
        return JsonResponse({"error": "Operator correction not found"}, status=404)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


# ---------------------------------------------------------------------------
# Model Governance APIs (Objective 4)
# ---------------------------------------------------------------------------

@require_POST
def model_approve(request, key):
    try:
        data = _json_body(request) if request.body else {}
        mv = model_governance.approve_model_version(
            key,
            approver=data.get("approver", "QA-Lead"),
            note=data.get("note", ""),
        )
        return JsonResponse({
            "id": str(mv.id),
            "version_tag": mv.version_tag,
            "status": mv.status,
            "approved_by": mv.approved_by,
            "approved_at": mv.approved_at.isoformat() if mv.approved_at else None,
            "approval_note": mv.approval_note,
        })
    except ModelVersion.DoesNotExist:
        return JsonResponse({"error": "Model version not found"}, status=404)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_GET
def models_compare(request):
    raw_recipe = (request.GET.get("recipe_id") or "").strip()
    sku = (request.GET.get("sku") or "").strip() or None
    recipe_uuid = None
    if raw_recipe:
        try:
            recipe_uuid = uuid.UUID(raw_recipe)
        except ValueError:
            return JsonResponse({"error": "Invalid recipe_id"}, status=400)
    data = model_governance.compare_models(recipe_id=recipe_uuid, product_code=sku)
    active_recipe = InspectionRecipe.objects.filter(pk=recipe_uuid).first() if recipe_uuid else None
    data["retraining_recommendation"] = model_governance.evaluate_retraining_recommendation(active_recipe)
    return JsonResponse(data)


# ---------------------------------------------------------------------------
# Industrial Integration APIs: OPC 40100-1 & MQTT (Objective 5)
# ---------------------------------------------------------------------------

@require_GET
def industrial_status(request):
    return JsonResponse(industrial_io.industrial_overview())


@require_POST
def industrial_opcua_command(request):
    try:
        data = _json_body(request)
        method = str(data.get("method") or "").strip()
        params = data.get("params") if isinstance(data.get("params"), dict) else {}
        res = industrial_io.opcua_adapter.execute_command(method, params)
        return JsonResponse(res, status=200 if res.get("ok") else (409 if res.get("queued_offline") else 400))
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def industrial_opcua_selftest(request):
    report = industrial_io.run_opcua_client_selftest()
    return JsonResponse(report, status=200 if report["passed"] else 500)


@require_POST
def validation_run(request):
    from django.conf import settings

    try:
        data = _json_body(request) if request.body else {}
        risk_profile = str(data.get("risk_profile") or "balanced").strip()
        if risk_profile not in {"high_recall", "balanced", "low_fpr"}:
            raise ValueError("Invalid risk_profile")
        suite_dir = (settings.BASE_DIR / "artifacts" / "validation-suite").resolve()
        report_path = (settings.BASE_DIR / "artifacts" / "validation-suite" / "latest-report.json").resolve()
        report = validation_program.run_validation_program(
            suite_dir,
            output_report=report_path,
            risk_profile=risk_profile,
            generate_if_missing=True,
        )
        return JsonResponse(report)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def industrial_mqtt_publish(request):
    try:
        data = _json_body(request)
        if "set_connected" in data:
            return JsonResponse(industrial_io.mqtt_adapter.set_connected(bool(data["set_connected"])))
        channel = str(data.get("channel") or "events").strip()
        payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        qos = int(data.get("qos", 1))
        retain = bool(data.get("retain", False))
        res = industrial_io.mqtt_adapter.publish_event(channel, payload, qos=qos, retain=retain)
        return JsonResponse(res, status=200 if res.get("ok") else 409)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


# ---------------------------------------------------------------------------
# Production & Quality Supervision Center (Objectives 6 & 7)
# ---------------------------------------------------------------------------

@ensure_csrf_cookie
@require_GET
def operations_center_page(request):
    plant_ops.ensure_default_plant_and_recipe()
    return render(request, "operations_center.html", {"nav_active": "operations"})


@require_GET
def operations_summary(request):
    try:
        hours = int(request.GET.get("hours") or "168")
    except ValueError:
        return JsonResponse({"error": "Invalid hours parameter"}, status=400)
    return JsonResponse(quality_analytics.build_operations_summary(hours=hours))
