from __future__ import annotations

import io
import json
import math
import uuid

from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from . import camera_adapters, model_governance, plant_ops, station
from .models import InspectionRecipe, ModelVersion, PlantProfile
from .vision import PROTOCOL_V2, decode, image_bytes, normalize_zones


def _json_body(request) -> dict:
    if request.content_type != "application/json":
        raise ValueError("Expected application/json")
    payload = json.loads(request.body or b"{}")
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return payload


def _clean_text(value, field_name: str, *, max_len: int = 80, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"Invalid {field_name}")
    cleaned = value.strip()
    if required and not cleaned:
        raise ValueError(f"{field_name} is required")
    if len(cleaned) > max_len or not cleaned.isprintable():
        raise ValueError(f"Invalid {field_name}")
    return cleaned


def _serialize_plant(plant: PlantProfile) -> dict:
    return {
        "id": str(plant.id),
        "plant_name": plant.plant_name,
        "area_name": plant.area_name,
        "line_name": plant.line_name,
        "station_name": plant.station_name,
        "equipment_name": plant.equipment_name,
        "camera_name": plant.camera_name,
        "source_type": plant.source_type,
        "source_type_label": plant.get_source_type_display(),
        "source_uri": plant.source_uri,
        "camera_params": plant.camera_params,
        "commissioning_state": plant.commissioning_state,
        "is_active": plant.is_active,
        "verification": plant_ops.source_verification_status(plant),
    }


def _serialize_model(mv: ModelVersion) -> dict:
    return {
        "id": str(mv.id),
        "recipe_id": str(mv.recipe_id),
        "version_tag": mv.version_tag,
        "protocol": mv.protocol,
        "artifact_path": mv.artifact_path,
        "artifact_sha256": mv.artifact_sha256,
        "dataset_manifest": mv.dataset_manifest,
        "metrics": mv.metrics,
        "validation_passed": mv.validation_passed,
        "validation_gate": mv.validation_gate,
        "status": mv.status,
        "approved_by": mv.approved_by,
        "approved_at": mv.approved_at,
        "approval_note": mv.approval_note,
        "created_at": mv.created_at,
        "deployed_at": mv.deployed_at,
    }


def _serialize_recipe(recipe: InspectionRecipe) -> dict:
    deployed = plant_ops.get_deployed_model(recipe)
    return {
        "id": str(recipe.id),
        "plant_id": str(recipe.plant_id),
        "plant_name": recipe.plant.plant_name,
        "line_name": recipe.plant.line_name,
        "station_name": recipe.plant.station_name,
        "name": recipe.name,
        "product_code": recipe.product_code,
        "inspection_type": recipe.inspection_type,
        "zones": recipe.zones or [],
        "classes": recipe.classes or ["good", "defect"],
        "risk_profile": recipe.risk_profile,
        "threshold_override": recipe.threshold_override,
        "plc_dry_run": recipe.plc_dry_run,
        "output_config": recipe.output_config or {},
        "is_active": recipe.is_active,
        "deployed_model": _serialize_model(deployed) if deployed else None,
        "updated_at": recipe.updated_at,
    }


@ensure_csrf_cookie
@require_GET
def studio(request):
    plant_ops.ensure_default_plant_and_recipe()
    return render(
        request,
        "plant_studio.html",
        {
            "nav_active": "plant",
            "source_types": PlantProfile.SourceType.choices,
            "inspection_types": InspectionRecipe.InspectionType.choices,
            "risk_profiles": InspectionRecipe.RiskProfile.choices,
        },
    )


@require_GET
def overview(request):
    plant, active_recipe = plant_ops.ensure_default_plant_and_recipe()
    plants = list(PlantProfile.objects.all())
    recipes_qs = list(InspectionRecipe.objects.select_related("plant").all())
    models_qs = list(ModelVersion.objects.filter(recipe=active_recipe).order_by("-created_at")[:25])
    drift = plant_ops.compute_drift_summary(active_recipe, window=50)
    commissioning = camera_adapters.build_commissioning_checklist(plant, recipe=active_recipe)
    governance = model_governance.compare_models(recipe_id=active_recipe.id, limit=25)
    retraining = model_governance.evaluate_retraining_recommendation(active_recipe)
    return JsonResponse({
        "active_plant_id": str(plant.id),
        "active_recipe_id": str(active_recipe.id),
        "plants": [_serialize_plant(p) for p in plants],
        "recipes": [_serialize_recipe(r) for r in recipes_qs],
        "models": [_serialize_model(m) for m in models_qs],
        "drift": drift,
        "commissioning": commissioning,
        "deployment_history": governance["deployment_history"],
        "retraining_recommendation": retraining,
        "reference_image_url": "/api/v1/plant/reference-image/",
    })


@require_POST
def profiles(request):
    try:
        data = _json_body(request)
        plant_id = data.get("id")
        source_type = _clean_text(data.get("source_type", "directory_replay"), "source_type", max_len=24)
        valid_sources = {choice[0] for choice in PlantProfile.SourceType.choices}
        if source_type not in valid_sources:
            raise ValueError("Invalid camera source type")
        source_uri = _clean_text(data.get("source_uri", ""), "source_uri", max_len=260, required=False)
        if source_type == PlantProfile.SourceType.DIRECTORY_REPLAY and source_uri:
            plant_ops.resolve_safe_path(source_uri, must_exist=True, expect_dir=True)

        camera_params = data.get("camera_params")
        if camera_params is not None:
            if not isinstance(camera_params, dict):
                raise ValueError("camera_params must be a JSON object")
            camera_params = camera_adapters.normalize_camera_params(camera_params)
        else:
            camera_params = {}

        fields = {
            "plant_name": _clean_text(data.get("plant_name"), "plant_name", max_len=80),
            "area_name": _clean_text(data.get("area_name", ""), "area_name", max_len=80, required=False),
            "line_name": _clean_text(data.get("line_name"), "line_name", max_len=80),
            "station_name": _clean_text(data.get("station_name"), "station_name", max_len=80),
            "equipment_name": _clean_text(data.get("equipment_name", ""), "equipment_name", max_len=80, required=False),
            "camera_name": _clean_text(data.get("camera_name", "Replay Camera"), "camera_name", max_len=80),
            "source_type": source_type,
            "source_uri": source_uri,
            "camera_params": camera_params,
        }
        if plant_id:
            plant = get_object_or_404(PlantProfile, pk=uuid.UUID(str(plant_id)))
            for k, v in fields.items():
                setattr(plant, k, v)
            plant.save()
            status_code = 200
        else:
            plant = PlantProfile.objects.create(**fields)
            status_code = 201
        return JsonResponse(_serialize_plant(plant), status=status_code)
    except (ValueError, TypeError, UnicodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def recipes(request):
    try:
        data = _json_body(request)
        recipe_id = data.get("id")
        plant_id = data.get("plant_id")
        if plant_id:
            plant = get_object_or_404(PlantProfile, pk=uuid.UUID(str(plant_id)))
        else:
            plant, _ = plant_ops.ensure_default_plant_and_recipe()

        inspection_type = _clean_text(data.get("inspection_type", "anomaly"), "inspection_type", max_len=32)
        if inspection_type not in {c[0] for c in InspectionRecipe.InspectionType.choices}:
            raise ValueError("Invalid inspection_type")
        risk_profile = _clean_text(data.get("risk_profile", "balanced"), "risk_profile", max_len=20)
        if risk_profile not in {c[0] for c in InspectionRecipe.RiskProfile.choices}:
            raise ValueError("Invalid risk_profile")

        raw_thresh = data.get("threshold_override")
        if raw_thresh in (None, ""):
            threshold_override = None
        else:
            threshold_override = float(raw_thresh)
            if not math.isfinite(threshold_override) or threshold_override <= 0:
                raise ValueError("threshold_override must be a positive finite number")

        zones = normalize_zones(data.get("zones")) if "zones" in data else None
        plc_dry_run = bool(data.get("plc_dry_run", True))

        fields = {
            "plant": plant,
            "name": _clean_text(data.get("name"), "name", max_len=100),
            "product_code": _clean_text(data.get("product_code"), "product_code", max_len=64),
            "inspection_type": inspection_type,
            "risk_profile": risk_profile,
            "threshold_override": threshold_override,
            "plc_dry_run": plc_dry_run,
        }
        if zones is not None:
            fields["zones"] = zones

        if recipe_id:
            recipe = get_object_or_404(InspectionRecipe.objects.select_related("plant"), pk=uuid.UUID(str(recipe_id)))
            for k, v in fields.items():
                setattr(recipe, k, v)
            recipe.save()
            status_code = 200
        else:
            fields.setdefault("zones", [])
            fields["classes"] = ["good", "defect"]
            fields["output_config"] = {"reject_action": "simulated_diverter", "plc_protocol": "dry_run_simulator"}
            recipe = InspectionRecipe.objects.create(**fields)
            status_code = 201
        return JsonResponse(_serialize_recipe(recipe), status=status_code)
    except (ValueError, TypeError, UnicodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def recipe_activate(request, key):
    try:
        recipe = plant_ops.activate_recipe(key)
        return JsonResponse(_serialize_recipe(recipe))
    except InspectionRecipe.DoesNotExist:
        return JsonResponse({"error": "Recipe not found"}, status=404)


@require_POST
def recipe_duplicate(request, key):
    try:
        data = _json_body(request) if request.body else {}
        copy = plant_ops.duplicate_recipe(
            key,
            new_name=data.get("name"),
            new_product_code=data.get("product_code"),
        )
        return JsonResponse(_serialize_recipe(copy), status=201)
    except InspectionRecipe.DoesNotExist:
        return JsonResponse({"error": "Recipe not found"}, status=404)
    except (ValueError, UnicodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def recipe_zones(request, key):
    try:
        data = _json_body(request)
        recipe = get_object_or_404(InspectionRecipe.objects.select_related("plant"), pk=key)
        zones = normalize_zones(data.get("zones") or [])
        # Validate that the combined mask does not exclude the entire frame when non-empty
        if zones:
            from .vision import build_zone_mask
            build_zone_mask(16, zones)
        recipe.zones = zones
        recipe.save(update_fields=["zones", "updated_at"])
        return JsonResponse(_serialize_recipe(recipe))
    except (ValueError, TypeError, UnicodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def recipe_train(request, key):
    try:
        data = _json_body(request)
        recipe = get_object_or_404(InspectionRecipe.objects.select_related("plant"), pk=key)
        dataset_dir = _clean_text(data.get("dataset_dir", "data/demo"), "dataset_dir", max_len=260)
        protocol = _clean_text(data.get("protocol", PROTOCOL_V2), "protocol", max_len=100)
        version_tag = data.get("version_tag")
        min_f1 = float(data.get("min_f1", 0.60))
        min_recall = float(data.get("min_recall", 0.50))
        max_fpr = float(data.get("max_fpr", 0.15))
        max_fnr = float(data.get("max_fnr", 1.0))
        for field_name, val in (("min_f1", min_f1), ("min_recall", min_recall), ("max_fpr", max_fpr), ("max_fnr", max_fnr)):
            if not math.isfinite(val) or not 0.0 <= val <= 1.0:
                raise ValueError(f"{field_name} must be a finite number between 0.0 and 1.0")
        mv = plant_ops.train_and_validate_model(
            recipe,
            dataset_dir,
            protocol=protocol,
            version_tag=version_tag,
            min_f1=min_f1,
            min_recall=min_recall,
            max_fpr=max_fpr,
            max_fnr=max_fnr,
        )
        return JsonResponse(_serialize_model(mv), status=201)
    except (ValueError, TypeError, UnicodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def model_deploy(request, key):
    try:
        mv = plant_ops.deploy_model_version(key)
        return JsonResponse(_serialize_model(mv))
    except ModelVersion.DoesNotExist:
        return JsonResponse({"error": "Model version not found"}, status=404)
    except (ValueError, OSError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_POST
def recipe_rollback(request, key):
    try:
        data = _json_body(request) if request.body else {}
        target_id = uuid.UUID(str(data["target_version_id"])) if data.get("target_version_id") else None
        mv = plant_ops.rollback_model_version(key, target_version_id=target_id)
        return JsonResponse(_serialize_model(mv))
    except (InspectionRecipe.DoesNotExist, ModelVersion.DoesNotExist):
        return JsonResponse({"error": "Recipe or model version not found"}, status=404)
    except (ValueError, OSError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_GET
def reference_image(request):
    names = station.files()
    if not names:
        return HttpResponse(status=404)
    root = station.active_replay_root()
    for name in names:
        try:
            raw = image_bytes(root / name)
            img = decode(raw, resize=False)
            img.thumbnail((640, 640))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return HttpResponse(buf.getvalue(), content_type="image/png")
        except (OSError, ValueError):
            continue
    return HttpResponse(status=404)


@require_GET
def drift_report(request):
    recipe = plant_ops.get_active_recipe()
    return JsonResponse(plant_ops.compute_drift_summary(recipe, window=50))
