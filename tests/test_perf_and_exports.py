import json
import uuid

import pytest

from visionline import cluster, plant_ops
from visionline.models import Inspection

pytestmark = pytest.mark.django_db


@pytest.fixture
def demo_env(tmp_path, settings):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path
    return replay_dir, model_path


def test_combined_status_includes_inspections_and_heatmap(client, demo_env):
    key = str(uuid.uuid4())
    resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "P-HEAT-01", "image": "000.png"}),
        content_type="application/json",
    )
    assert resp.status_code == 201

    status_resp = client.get("/api/v1/station/status/?include=inspections")
    assert status_resp.status_code == 200
    payload = status_resp.json()
    assert "items" in payload and len(payload["items"]) == 1
    latest = payload["items"][0]
    assert latest["part_id"] == "P-HEAT-01"
    heatmap = latest["telemetry"].get("heatmap")
    assert isinstance(heatmap, list) and len(heatmap) == 16 and len(heatmap[0]) == 16


def test_preview_uses_immutable_etag_and_304(client, demo_env):
    key = str(uuid.uuid4())
    resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "P-CACHE-01", "image": "000.png"}),
        content_type="application/json",
    )
    assert resp.status_code == 201
    url = resp.json()["image_url"]

    first = client.get(url)
    assert first.status_code == 200
    assert first["Content-Type"] in {"image/webp", "image/png"}
    assert "immutable" in first["Cache-Control"]
    etag = first["ETag"]
    assert etag

    second = client.get(url, HTTP_IF_NONE_MATCH=etag)
    assert second.status_code == 304


def test_export_inspections_csv_and_jsonl(client, demo_env):
    key = str(uuid.uuid4())
    resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "P-EXP-01", "image": "000.png"}),
        content_type="application/json",
    )
    assert resp.status_code == 201

    csv_resp = client.get("/api/v1/inspections/export/?format=csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp["Content-Type"]
    body = csv_resp.content.decode("utf-8")
    assert "part_id" in body and "P-EXP-01" in body

    jsonl_resp = client.get("/api/v1/inspections/export/?format=jsonl")
    assert jsonl_resp.status_code == 200
    lines = [line for line in jsonl_resp.content.decode("utf-8").splitlines() if line.strip()]
    assert len(lines) == Inspection.objects.count()
    assert json.loads(lines[0])["part_id"] == "P-EXP-01"

    bad = client.get("/api/v1/inspections/export/?format=xml")
    assert bad.status_code == 400


def test_drift_summary_caches_and_includes_series(client, demo_env):
    plant_ops._DRIFT_CACHE.clear()
    key = str(uuid.uuid4())
    client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "P-DRIFT-01", "image": "000.png"}),
        content_type="application/json",
    )
    first = plant_ops.compute_drift_summary(None, window=30)
    second = plant_ops.compute_drift_summary(None, window=30)
    assert first is second
    assert isinstance(first["series"], list) and len(first["series"]) == 1
    assert first["series"][0]["part_id"] == "P-DRIFT-01"
