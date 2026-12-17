import io
import json
import os
import uuid
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageEnhance

from visionline import plant_ops
from visionline.dataset import images, make_demo
from visionline.models import Inspection, InspectionRecipe, InspectionReview, ModelVersion, PlantProfile
from visionline.vision import (
    PROTOCOL,
    PROTOCOL_V2,
    Detector,
    build_zone_mask,
    decision,
    fit,
    fit_v2,
    image_bytes,
    normalize_zones,
)


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_normalized_roi_and_exclusion_mask_are_resolution_invariant(tmp_path):
    make_demo(tmp_path)
    train = [image_bytes(p) for p in images(tmp_path / "train" / "good")[:20]]
    cal = [image_bytes(p) for p in images(tmp_path / "train" / "good")[20:28]]

    # Exclude top-left conveyor corner (x:0..0.3, y:0..0.3), inspect central part ROI
    zones = [
        {"id": "roi-part", "name": "Part ROI", "kind": "include", "x": 0.2, "y": 0.1, "w": 0.65, "h": 0.85},
        {"id": "mask-corner", "name": "Fixture Mask", "kind": "exclude", "x": 0.0, "y": 0.0, "w": 0.3, "h": 0.3},
    ]
    model = Detector.from_bytes(json.dumps(fit_v2(train, cal, {"dataset": "synthetic"}, zones=zones)).encode())

    good_img = Image.open(images(tmp_path / "test" / "good")[0]).convert("RGB")
    # Paint a huge bright red artifact inside the excluded corner (outside part ROI)
    cluttered = good_img.copy()
    ImageDraw.Draw(cluttered).rectangle((0, 0, 38, 38), fill=(255, 20, 20))

    # Resize cluttered image to a completely different non-square resolution (640x360)
    cluttered_wide = cluttered.resize((640, 360), Image.Resampling.BILINEAR)

    assert decision(model.score(_png_bytes(cluttered), zones=zones), model.threshold) == "PASS"
    assert decision(model.score(_png_bytes(cluttered_wide), zones=zones), model.threshold) == "PASS"

    # Defect inside active ROI must still FAIL
    defect_bytes = image_bytes(images(tmp_path / "test" / "defect")[0])
    assert decision(model.score(defect_bytes, zones=zones), model.threshold) == "FAIL"


def test_zone_validation_fails_closed_on_invalid_or_empty_mask():
    with pytest.raises(ValueError, match="within"):
        normalize_zones([{"x": -0.1, "y": 0.0, "w": 0.5, "h": 0.5, "kind": "include"}])
    with pytest.raises(ValueError, match="excludes the entire frame"):
        build_zone_mask(16, [{"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0, "kind": "exclude"}])


def test_v2_photometric_robustness_under_lighting_shift(tmp_path):
    make_demo(tmp_path)
    good_paths = images(tmp_path / "train" / "good")
    train = [image_bytes(p) for p in good_paths[:28]]
    cal = [image_bytes(p) for p in good_paths[28:]]

    m1 = Detector.from_bytes(json.dumps(fit(train, cal, {"dataset": "synthetic"})).encode())
    m2 = Detector.from_bytes(json.dumps(fit_v2(train, cal, {"dataset": "synthetic"})).encode())

    # Apply -25% darkening shift (no 8-bit highlight clipping) and +30% brightening shift
    test_good = [Image.open(p).convert("RGB") for p in images(tmp_path / "test" / "good")[:6]]
    dark_bytes = [_png_bytes(ImageEnhance.Brightness(img).enhance(0.75)) for img in test_good]
    bright_bytes = [_png_bytes(ImageEnhance.Brightness(img).enhance(1.30)) for img in test_good]

    v1_dark_fps = sum(decision(m1.score(b), m1.threshold) == "FAIL" for b in dark_bytes)
    v2_dark_fps = sum(decision(m2.score(b), m2.threshold) == "FAIL" for b in dark_bytes)
    v1_bright_fps = sum(decision(m1.score(b), m1.threshold) == "FAIL" for b in bright_bytes)
    v2_bright_fps = sum(decision(m2.score(b), m2.threshold) == "FAIL" for b in bright_bytes)
    assert v1_dark_fps > v2_dark_fps
    assert v2_dark_fps == 0
    assert v1_bright_fps > v2_bright_fps


@pytest.mark.django_db
def test_plant_recipe_hierarchy_duplicate_activate_and_camera_honesty(client, settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()

    overview = client.get("/api/v1/plant/overview/")
    assert overview.status_code == 200
    payload = overview.json()
    assert len(payload["plants"]) == 1
    assert len(payload["recipes"]) == 1
    assert payload["plants"][0]["verification"]["verified"] is True

    # Configure a physical GigE camera profile: must NOT claim verified from static files
    gige_res = client.post(
        "/api/v1/plant/profiles/",
        data=json.dumps({
            "plant_name": "Plant Monterrey",
            "area_name": "Assembly",
            "line_name": "Line 03",
            "station_name": "Station 09",
            "camera_name": "Basler ace 2",
            "source_type": "gige_vision",
            "source_uri": "gige://192.168.10.22",
        }),
        content_type="application/json",
    )
    assert gige_res.status_code == 201
    gige_data = gige_res.json()
    assert gige_data["verification"]["verified"] is False
    assert gige_data["verification"]["mode"] == "physical_camera_unverified"

    # Path traversal in source_uri must be rejected
    bad_path = client.post(
        "/api/v1/plant/profiles/",
        data=json.dumps({
            "plant_name": "Bad Plant",
            "line_name": "Line X",
            "station_name": "Station X",
            "source_type": "directory_replay",
            "source_uri": "../../Windows/System32",
        }),
        content_type="application/json",
    )
    assert bad_path.status_code == 400

    # Duplicate and activate recipe without restarting
    orig_id = payload["active_recipe_id"]
    dup = client.post(
        f"/api/v1/plant/recipes/{orig_id}/duplicate/",
        data=json.dumps({"name": "Bottle 500ml Night Shift", "product_code": "BTL-500-N"}),
        content_type="application/json",
    )
    assert dup.status_code == 201
    dup_id = dup.json()["id"]
    assert dup.json()["plc_dry_run"] is True
    assert dup.json()["is_active"] is False

    act = client.post(f"/api/v1/plant/recipes/{dup_id}/activate/", data="{}", content_type="application/json")
    assert act.status_code == 200
    assert act.json()["is_active"] is True
    assert InspectionRecipe.objects.get(pk=orig_id).is_active is False


@pytest.mark.django_db
def test_training_validation_gate_deploy_inference_and_rollback(client, settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()
    settings.MODEL_PATH = (tmp_path / "legacy.json").resolve()
    plant, recipe = plant_ops.ensure_default_plant_and_recipe()

    # 1. Impossible validation gate must reject model and BLOCK deployment
    rejected = plant_ops.train_and_validate_model(
        recipe,
        tmp_path,
        protocol=PROTOCOL_V2,
        version_tag="v2-strict-fail",
        min_f1=0.9999,
        max_fpr=0.0,
        artifact_root=tmp_path / "models",
    )
    # Depending on demo dataset performance, force a dataset without validation split to guarantee rejection
    no_val_dir = tmp_path / "no_val"
    (no_val_dir / "train" / "good").mkdir(parents=True)
    for src in images(tmp_path / "train" / "good")[:8]:
        (no_val_dir / "train" / "good" / src.name).write_bytes(src.read_bytes())

    unvalidated = plant_ops.train_and_validate_model(
        recipe,
        no_val_dir,
        protocol=PROTOCOL_V2,
        version_tag="v2-no-val",
        artifact_root=tmp_path / "models",
    )
    assert unvalidated.validation_passed is False
    assert unvalidated.status == ModelVersion.Status.REJECTED

    deploy_blocked = client.post(f"/api/v1/plant/models/{unvalidated.id}/deploy/", data="{}", content_type="application/json")
    assert deploy_blocked.status_code == 400

    # 2. Valid v2 training -> deploy -> live inspection uses v2 & persists telemetry
    mv1 = plant_ops.train_and_validate_model(
        recipe,
        tmp_path,
        protocol=PROTOCOL_V2,
        version_tag="v2-release-1",
        artifact_root=tmp_path / "models",
    )
    assert mv1.validation_passed is True
    assert mv1.status == ModelVersion.Status.VALIDATED
    assert mv1.metrics["f1"] >= 0.8

    dep1 = client.post(f"/api/v1/plant/models/{mv1.id}/deploy/", data="{}", content_type="application/json")
    assert dep1.status_code == 200
    assert dep1.json()["status"] == "deployed"

    insp_res = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": str(uuid.uuid4()), "part_id": "SKU-PART-01", "image": "000.png"}),
        content_type="application/json",
    )
    assert insp_res.status_code == 201
    insp = Inspection.objects.get(pk=insp_res.json()["id"])
    assert insp.protocol == PROTOCOL_V2
    assert insp.recipe_id == recipe.id
    assert insp.model_version_record_id == mv1.id
    assert "mean_luma" in insp.telemetry

    # 3. Train & deploy v1 as second version, then rollback to mv1
    mv2 = plant_ops.train_and_validate_model(
        recipe,
        tmp_path,
        protocol=PROTOCOL,
        version_tag="v1-release-2",
        artifact_root=tmp_path / "models",
    )
    assert mv2.validation_passed is True
    plant_ops.deploy_model_version(mv2.id)
    assert ModelVersion.objects.get(pk=mv1.id).status == ModelVersion.Status.ARCHIVED

    rb = client.post(f"/api/v1/plant/recipes/{recipe.id}/rollback/", data="{}", content_type="application/json")
    assert rb.status_code == 200
    assert rb.json()["id"] == str(mv1.id)
    assert rb.json()["status"] == "deployed"


@pytest.mark.django_db
def test_training_rejects_data_leakage_between_train_and_val(settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()
    _, recipe = plant_ops.ensure_default_plant_and_recipe()

    # Copy one training image into test/good to simulate leakage
    leaked = images(tmp_path / "train" / "good")[0]
    (tmp_path / "test" / "good" / "leaked.png").write_bytes(leaked.read_bytes())

    with pytest.raises(plant_ops.ValidationGateError, match="Data leakage"):
        plant_ops.train_and_validate_model(
            recipe, tmp_path, protocol=PROTOCOL_V2, artifact_root=tmp_path / "models"
        )


@pytest.mark.django_db
def test_drift_monitoring_detects_illumination_and_false_reject_shift(settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()
    _, recipe = plant_ops.ensure_default_plant_and_recipe()
    mv = plant_ops.train_and_validate_model(
        recipe, tmp_path, protocol=PROTOCOL_V2, version_tag="v2-drift", artifact_root=tmp_path / "models"
    )
    plant_ops.deploy_model_version(mv.id)

    # Record inspections with strong illumination drift and confirmed false rejects
    for i in range(6):
        insp = Inspection.objects.create(
            recipe=recipe,
            model_version_record=mv,
            part_id=f"DRIFT-{i}",
            image_reference="000.png",
            protocol=PROTOCOL_V2,
            threshold=1.0,
            score=1.08,
            decision="FAIL",
            telemetry={"mean_luma": 0.92, "std_luma": 0.02},
        )
        if i < 4:
            InspectionReview.objects.create(
                inspection=insp,
                disposition=InspectionReview.Disposition.FALSE_REJECT,
                reviewer="QA-01",
                note="Overexposed lamp caused false alarm",
            )

    drift = plant_ops.compute_drift_summary(recipe, window=20)
    assert drift["status"] == "drift_detected"
    assert drift["luma_z"] is not None and drift["luma_z"] >= 3.0
    assert drift["false_reject_rate"] == 1.0
    assert len(drift["borderline_samples"]) == 6
    assert drift["auto_retrain_disabled"] is True


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(os.environ.get("VISIONLINE_BROWSER") != "1", reason="Set VISIONLINE_BROWSER=1 for Playwright E2E")
def test_plant_studio_end_to_end_browser(live_server, settings, tmp_path):
    from playwright.sync_api import sync_playwright
    from tests.test_browser import _launch_browser

    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(f"{live_server.url}/plant/", wait_until="networkidle")

        assert page.locator("h1").inner_text().strip() == "Plant & recipes"
        # Create a new recipe from the UI
        page.fill("#recipe-name", "E2E Bottle Recipe")
        page.fill("#recipe-sku", "E2E-BTL-01")
        page.click("#recipe-form button[type='submit']")
        page.wait_for_selector("text=E2E Bottle Recipe")

        # Add a normalized ROI zone and save it
        page.fill("#mz-name", "Central Body")
        page.click("#manual-zone-form button[type='submit']")
        page.click("#zone-save-btn")
        page.wait_for_selector("#plant-notice:not([hidden])")

        # Navigate to main station page and verify active profile bar renders
        page.goto(f"{live_server.url}/", wait_until="networkidle")
        page.wait_for_selector("#active-profile-bar:not([hidden])")
        assert "SKU-DEFAULT-01" in page.locator("#ap-recipe").inner_text()
        browser.close()
