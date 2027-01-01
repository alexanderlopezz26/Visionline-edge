"""Comprehensive tests for VisionLine Industrial Vision Platform (Objectives 1-7)."""
from __future__ import annotations

import io
import json
import os
import uuid
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from visionline import (
    camera_adapters,
    cluster,
    industrial_io,
    model_governance,
    plant_ops,
    validation_program,
)
from visionline.dataset import make_demo
from visionline.models import (
    IndustrialCommandAudit,
    Inspection,
    InspectionReview,
    ModelDeploymentEvent,
    ModelVersion,
    OperatorCorrection,
    PlantProfile,
)
from visionline.vision import PROTOCOL, PROTOCOL_V2


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Objectives 1 & 7: Multi-condition Industrial Validation & Full Metrics
# ---------------------------------------------------------------------------

def test_industrial_validation_program_and_metrics(tmp_path):
    report = validation_program.run_validation_program(
        tmp_path / "suite",
        output_report=tmp_path / "report.json",
        risk_profile="balanced",
        generate_if_missing=True,
    )
    assert (tmp_path / "report.json").is_file()
    assert report["sku_count"] == 3
    assert report["academic_benchmark_separation"]["mvtec_ad_status"] == "academic_benchmark_only"
    assert report["academic_benchmark_separation"]["industrial_commissioning_claimed"] is False
    assert validation_program.DATASET_LICENSE_POLICY["mvtec-ad"]["commercial_allowed"] is False

    for sku_rep in report["skus"]:
        assert sku_rep["leakage_audit"]["leakage_detected"] is False
        assert set(sku_rep["split_counts"].keys()) == {"train", "calibration", "validation", "test"}
        assert PROTOCOL in sku_rep["protocols"]
        assert PROTOCOL_V2 in sku_rep["protocols"]

        v2_test = sku_rep["protocols"][PROTOCOL_V2]["test"]
        for metric_key in (
            "auroc",
            "precision",
            "recall",
            "f1",
            "fpr",
            "fnr",
            "false_rejects",
            "false_accepts",
            "latency_p50_ms",
            "latency_p95_ms",
            "throughput_fps",
            "availability",
            "by_condition",
            "by_defect",
        ):
            assert metric_key in v2_test
        assert "lighting_shift" in v2_test["by_condition"]
        assert "position_shift" in v2_test["by_condition"]
        assert "focus_blur" in v2_test["by_condition"]
        assert "exposure_shift" in v2_test["by_condition"]
        assert "alternate_camera" in v2_test["by_condition"]
        assert "by_camera" in v2_test and len(v2_test["by_camera"]) >= 2
        assert sku_rep["station"] and sku_rep["recipe"] and len(sku_rep["cameras"]) >= 2
        assert "unknown_product" in v2_test["by_defect"]
        # Unknown foreign products must be detected reliably
        assert v2_test["by_defect"]["unknown_product"]["recall"] == 1.0


def test_validation_program_blocks_exact_and_near_duplicate_cross_split_leakage(tmp_path):
    validation_program.generate_industrial_validation_suite(
        tmp_path / "suite",
        products=(validation_program.INDUSTRIAL_PRODUCTS[0],),
    )
    sku_dir = tmp_path / "suite" / "ALU-HSG-100"
    train_sample = sorted((sku_dir / "train" / "good").glob("*.png"))[0]

    # Re-encode as high-quality JPEG into test/good -> different SHA-256, near-identical pixels must be blocked
    img = Image.open(train_sample).convert("RGB")
    img.save(sku_dir / "test" / "good" / "near_leaked.jpg", format="JPEG", quality=96)

    with pytest.raises(validation_program.LeakageError, match="Near-duplicate"):
        validation_program.run_sku_validation(sku_dir)


# ---------------------------------------------------------------------------
# Objective 2: Camera Adapters, Quality Verification & Guided Commissioning
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_camera_adapters_honesty_quality_and_guided_commissioning(client, settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()

    # Underexposed dark image fails quality check
    dark_raw = _png_bytes(Image.new("RGB", (200, 200), (5, 5, 5)))
    dark_q = camera_adapters.assess_image_quality(dark_raw)
    assert dark_q["status"] == "fail"
    assert dark_q["issues"]

    plant, _recipe = plant_ops.ensure_default_plant_and_recipe()
    probe_resp = client.post(f"/api/v1/plant/profiles/{plant.id}/probe/", data="{}", content_type="application/json")
    assert probe_resp.status_code == 200
    assert probe_resp.json()["probe"]["verified"] is True

    cap_resp = client.post(
        f"/api/v1/plant/profiles/{plant.id}/test-capture/", data="{}", content_type="application/json"
    )
    assert cap_resp.status_code == 200
    cap_data = cap_resp.json()
    assert cap_data["capture"]["captured"] is True
    assert cap_data["capture"]["quality"]["sharpness_score"] >= 0
    assert cap_data["commissioning"]["completed_steps"] >= 4
    assert cap_data["preview_url"]

    img_resp = client.get(cap_data["preview_url"])
    assert img_resp.status_code == 200
    assert img_resp["Content-Type"] == "image/png"

    disc_resp = client.get("/api/v1/plant/devices/discover/")
    assert disc_resp.status_code == 200
    disc_data = disc_resp.json()
    assert disc_data["sdk_readiness"]["gige_vision_verified"] is False
    assert len(disc_data["replay_sources"]) >= 1

    # USB, RTSP, and GigE Vision must NEVER claim verified from recorded files
    for src_type, uri in (
        (PlantProfile.SourceType.USB_CAMERA, "0"),
        (PlantProfile.SourceType.RTSP_STREAM, "rtsp://192.168.1.50:554/stream1"),
        (PlantProfile.SourceType.GIGE_VISION, "gige://192.168.10.22"),
    ):
        p = PlantProfile.objects.create(
            plant_name="Plant B",
            line_name="Line 2",
            station_name="Station 2",
            camera_name=f"Cam-{src_type}",
            source_type=src_type,
            source_uri=uri,
        )
        res = camera_adapters.get_camera_adapter(p).probe()
        assert res["verified"] is False
        assert res["hardware_validated"] is False


# ---------------------------------------------------------------------------
# Objective 3: Dataset Studio, Labeling, Duplicates, Export & Human Corrections
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_dataset_studio_duplicate_blocking_export_and_correction_approval(client, settings, tmp_path):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path

    # Create dataset collection
    col_resp = client.post(
        "/api/v1/datasets/",
        data=json.dumps({
            "name": "Housing Lot 1",
            "product_code": "ALU-HSG-100",
            "version_tag": "v1.2",
            "categories": ["good", "scratch", "stain"],
        }),
        content_type="application/json",
    )
    assert col_resp.status_code == 201
    col_id = col_resp.json()["id"]

    sample_a = (replay_dir / "000.png").read_bytes()
    sample_b = (replay_dir / "001.png").read_bytes()

    # Upload normal image to train
    up1 = client.post(
        f"/api/v1/datasets/{col_id}/samples/",
        {
            "image": SimpleUploadedFile("ok_01.png", sample_a, content_type="image/png"),
            "split": "train",
            "label": "good",
            "capture_conditions": json.dumps({"lighting": "nominal_led", "camera": "cam_a"}),
        },
    )
    assert up1.status_code == 201
    sample_id = up1.json()["sample"]["id"]
    assert len(up1.json()["sample"]["perceptual_hash"]) == 16

    # Re-uploading identical image to validation split MUST be blocked (cross-split leakage)
    leak = client.post(
        f"/api/v1/datasets/{col_id}/samples/",
        {
            "image": SimpleUploadedFile("ok_01_copy.png", sample_a, content_type="image/png"),
            "split": "validation",
            "label": "good",
        },
    )
    assert leak.status_code == 400
    assert "Duplicate leakage blocked" in leak.json()["error"]

    # Upload distinct defect image to validation with normalized defect region
    up2 = client.post(
        f"/api/v1/datasets/{col_id}/samples/",
        {
            "image": SimpleUploadedFile("def_01.png", sample_b, content_type="image/png"),
            "split": "validation",
            "label": "scratch",
            "regions": json.dumps([{"category": "scratch", "x": 0.25, "y": 0.30, "w": 0.20, "h": 0.15}]),
        },
    )
    assert up2.status_code == 201
    assert len(up2.json()["sample"]["regions"]) == 1

    # Annotate sample
    ann = client.post(
        f"/api/v1/datasets/samples/{sample_id}/annotate/",
        data=json.dumps({"capture_conditions": {"lighting": "led_5500k"}}),
        content_type="application/json",
    )
    assert ann.status_code == 200
    assert ann.json()["capture_conditions"]["lighting"] == "led_5500k"

    # Export reproducible ZIP bundle
    exp = client.get(f"/api/v1/datasets/{col_id}/export/")
    assert exp.status_code == 200
    assert exp["X-Dataset-SHA256"]
    with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["sample_count"] == 2
        assert manifest["product_code"] == "ALU-HSG-100"

    # Operator correction workflow: never auto-trains; requires explicit engineering approval
    insp_resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": str(uuid.uuid4()), "part_id": "CORR-PART-01", "image": "001.png"}),
        content_type="application/json",
    )
    assert insp_resp.status_code == 201
    insp_id = insp_resp.json()["id"]
    before_models = ModelVersion.objects.count()

    corr_resp = client.post(
        "/api/v1/corrections/",
        data=json.dumps({
            "inspection_id": insp_id,
            "operator_name": "OP-07",
            "corrected_label": "scratch",
            "rationale": "Confirmed hairline scratch under side light",
        }),
        content_type="application/json",
    )
    assert corr_resp.status_code == 201
    corr_id = corr_resp.json()["id"]
    assert corr_resp.json()["approval_status"] == OperatorCorrection.ApprovalStatus.PENDING
    assert ModelVersion.objects.count() == before_models  # zero auto-training

    # Engineering approval promotes image into dataset without triggering training
    rev_resp = client.post(
        f"/api/v1/corrections/{corr_id}/review/",
        data=json.dumps({
            "approve": True,
            "reviewer": "ENG-01",
            "review_note": "Verified defect evidence",
            "collection_id": col_id,
            "target_split": "validation",
        }),
        content_type="application/json",
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["approval_status"] == OperatorCorrection.ApprovalStatus.APPROVED
    assert rev_resp.json()["promoted_sample_id"] is not None
    assert ModelVersion.objects.count() == before_models  # still zero auto-training

    # Custom category, version bump, and bulk directory import
    cat_resp = client.post(
        f"/api/v1/datasets/{col_id}/categories/",
        data=json.dumps({"category": "hairline_crack"}),
        content_type="application/json",
    )
    assert cat_resp.status_code == 200
    assert "hairline_crack" in cat_resp.json()["categories"]

    bump_resp = client.post(
        f"/api/v1/datasets/{col_id}/bump-version/",
        data=json.dumps({"note": "Added verified scratch evidence"}),
        content_type="application/json",
    )
    assert bump_resp.status_code == 200
    assert bump_resp.json()["version_tag"] == "v1.3"
    assert bump_resp.json()["training_dir"]

    bulk_resp = client.post(
        f"/api/v1/datasets/{col_id}/import-directory/",
        data=json.dumps({"directory": str(replay_dir.parent / "train" / "good"), "split": "calibration", "label": "good"}),
        content_type="application/json",
    )
    assert bulk_resp.status_code == 200
    assert bulk_resp.json()["imported"] >= 1


# ---------------------------------------------------------------------------
# Objective 4: Model Governance (Approval, Comparison, History, Retraining)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_model_governance_approval_comparison_history_and_retraining(client, settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()
    _, recipe = plant_ops.ensure_default_plant_and_recipe()

    mv = plant_ops.train_and_validate_model(
        recipe, tmp_path, protocol=PROTOCOL_V2, version_tag="v2-gov-1", artifact_root=tmp_path / "models"
    )
    assert mv.validation_passed is True

    app = client.post(
        f"/api/v1/plant/models/{mv.id}/approve/",
        data=json.dumps({"approver": "QA-Lead", "note": "Independent split verified"}),
        content_type="application/json",
    )
    assert app.status_code == 200
    assert app.json()["status"] == ModelVersion.Status.APPROVED
    assert app.json()["approved_by"] == "QA-Lead"

    dep = client.post(f"/api/v1/plant/models/{mv.id}/deploy/", data="{}", content_type="application/json")
    assert dep.status_code == 200
    assert ModelDeploymentEvent.objects.filter(recipe=recipe).count() == 2  # approved + deployed

    cmp_resp = client.get(f"/api/v1/plant/models/compare/?sku={recipe.product_code}")
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert len(cmp_data["models"]) == 1
    assert len(cmp_data["deployment_history"]) == 2
    assert cmp_data["retraining_recommendation"]["auto_retrain_disabled"] is True

    # Simulate demonstrable degradation (luminance drift + false rejects) -> retraining recommended
    for i in range(6):
        insp = Inspection.objects.create(
            recipe=recipe,
            model_version_record=mv,
            part_id=f"DEG-{i}",
            image_reference="000.png",
            protocol=PROTOCOL_V2,
            threshold=1.0,
            score=1.15,
            decision="FAIL",
            telemetry={"mean_luma": 0.94, "std_luma": 0.01},
        )
        if i < 4:
            InspectionReview.objects.create(
                inspection=insp,
                disposition=InspectionReview.Disposition.FALSE_REJECT,
                reviewer="QA-01",
                note="Drift false alarm",
            )
    advisory = model_governance.evaluate_retraining_recommendation(recipe)
    assert advisory["recommended"] is True
    assert advisory["urgency"] in {"recommended", "urgent"}
    assert advisory["auto_retrain_disabled"] is True


# ---------------------------------------------------------------------------
# Objective 5: OPC 40100-1 Machine Vision & MQTT Industrial Integration
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_opcua_40100_1_and_mqtt_adapters_disconnect_recovery_and_audit(client, settings, tmp_path):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path
    _, recipe = plant_ops.ensure_default_plant_and_recipe()

    # Reset singleton adapters cleanly
    industrial_io.opcua_adapter._connected = True
    industrial_io.opcua_adapter._state = "Ready"
    industrial_io.mqtt_adapter._connected = True

    # Prepare authorized recipe via OPC 40100-1
    prep = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "PrepareRecipe", "params": {"ExternalId": recipe.product_code}}),
        content_type="application/json",
    )
    assert prep.status_code == 200
    assert prep.json()["result"]["ExternalId"] == recipe.product_code

    # Unauthorized recipe must be rejected
    bad_prep = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "PrepareRecipe", "params": {"ExternalId": "UNAUTHORIZED-SKU"}}),
        content_type="application/json",
    )
    assert bad_prep.status_code == 400

    # Execute StartSingleJob -> real inspection + SHA-256 + DryRun=True
    job = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "StartSingleJob", "params": {"part_id": "OPC-JOB-01", "image": "000.png"}}),
        content_type="application/json",
    )
    assert job.status_code == 200
    job_res = job.json()["result"]
    assert job_res["DryRun"] is True
    assert job_res["ProcessingResult"] in {"PASS", "FAIL"}
    assert len(job_res["ImageSha256"]) == 64

    # Acknowledge result & release handle
    ack = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "AcknowledgeResult", "params": {"ResultId": job_res["ResultId"]}}),
        content_type="application/json",
    )
    assert ack.status_code == 200

    # Disconnect -> command queues offline -> Reconnect recovers queued event
    client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "SimulateDisconnect"}),
        content_type="application/json",
    )
    queued = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "GetRecipeList"}),
        content_type="application/json",
    )
    assert queued.status_code == 409
    assert queued.json()["queued_offline"] is True

    rec = client.post(
        "/api/v1/industrial/opcua/command/",
        data=json.dumps({"method": "Reconnect"}),
        content_type="application/json",
    )
    assert rec.status_code == 200
    assert rec.json()["result"]["recovered_events"] >= 1

    # MQTT publish, disconnect queue, and reconnect recovery
    mq_ok = client.post(
        "/api/v1/industrial/mqtt/publish/",
        data=json.dumps({"channel": "results", "qos": 1, "payload": {"part_id": "OPC-JOB-01", "decision": "PASS"}}),
        content_type="application/json",
    )
    assert mq_ok.status_code == 200
    assert mq_ok.json()["dry_run"] is True
    assert mq_ok.json()["topic"].startswith("visionline/")

    client.post(
        "/api/v1/industrial/mqtt/publish/",
        data=json.dumps({"set_connected": False}),
        content_type="application/json",
    )
    mq_q = client.post(
        "/api/v1/industrial/mqtt/publish/",
        data=json.dumps({"channel": "alarms", "qos": 1, "payload": {"alarm": "drift"}}),
        content_type="application/json",
    )
    assert mq_q.status_code == 409
    assert mq_q.json()["queued_offline"] is True

    mq_rec = client.post(
        "/api/v1/industrial/mqtt/publish/",
        data=json.dumps({"set_connected": True}),
        content_type="application/json",
    )
    assert mq_rec.status_code == 200
    assert mq_rec.json()["recovered_events"] >= 1
    assert IndustrialCommandAudit.objects.filter(dry_run=True).count() >= 7

    # Complete OPC 40100-1 loopback client self-test (including timeout + reset + disconnect + recovery)
    selftest = client.post("/api/v1/industrial/opcua/selftest/", data="{}", content_type="application/json")
    assert selftest.status_code == 200
    st_data = selftest.json()
    assert st_data["passed"] is True
    assert st_data["physical_plc_commissioned"] is False
    assert st_data["dry_run"] is True
    assert st_data["passed_steps"] == st_data["total_steps"] >= 10


# ---------------------------------------------------------------------------
# Objective 6: Production & Quality Center Analytics (Shifts, Pareto, Shift)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_operations_center_pareto_shifts_and_distribution_shift(client, settings, tmp_path):
    make_demo(tmp_path)
    settings.REPLAY_ROOT = (tmp_path / "replay").resolve()
    _, recipe = plant_ops.ensure_default_plant_and_recipe()

    # Create 10 PASS baseline captures followed by 10 FAIL captures to trigger distribution shift
    for i in range(20):
        is_fail = i >= 10
        insp = Inspection.objects.create(
            recipe=recipe,
            part_id=f"OPS-{i:03d}",
            image_reference="000.png",
            protocol=PROTOCOL_V2,
            threshold=1.0,
            score=1.4 if is_fail else 0.4,
            decision="FAIL" if is_fail else "PASS",
            inference_ms=14.0,
            latency_ms=22.0,
        )
        if is_fail and i < 16:
            OperatorCorrection.objects.create(
                inspection=insp,
                operator_name="OP-01",
                machine_decision="FAIL",
                corrected_label="scratch",
                is_anomalous=True,
                rationale="Scratch defect",
            )

    page_resp = client.get("/operations/")
    assert page_resp.status_code == 200
    ds_resp = client.get("/datasets/")
    assert ds_resp.status_code == 200

    summary_resp = client.get("/api/v1/operations/summary/")
    assert summary_resp.status_code == 200
    data = summary_resp.json()
    assert data["kpis"]["total_inspections"] == 20
    assert data["kpis"]["ok"] == 10
    assert data["kpis"]["ng"] == 10
    assert data["kpis"]["yield_pct"] == 50.0
    assert len(data["shifts"]) == 3
    assert data["pareto"][0]["category"] == "scratch"
    assert data["pareto"][-1]["cumulative_pct"] == 100.0
    assert data["distribution_shift"]["shift_detected"] is True
    assert len(data["by_sku"]) >= 1
    assert len(data["by_station"]) >= 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(os.environ.get("VISIONLINE_BROWSER") != "1", reason="Set VISIONLINE_BROWSER=1 for Playwright E2E")
def test_industrial_platform_pages_responsive_and_zero_overflow(live_server, settings, tmp_path):
    from playwright.sync_api import sync_playwright
    from tests.test_browser import _launch_browser

    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        for route in ("/", "/plant/", "/datasets/", "/operations/"):
            for width in (360, 390, 768, 1024, 1440):
                page.set_viewport_size({"width": width, "height": 844})
                page.goto(f"{live_server.url}{route}", wait_until="networkidle")
                overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 0, f"Horizontal overflow {overflow}px on {route} at {width}px"
        assert errors == []
        browser.close()
