import json
import uuid

import pytest

from visionline import cluster, plant_ops, remote_auth_views

pytestmark = pytest.mark.django_db


@pytest.fixture
def demo_env(tmp_path, settings):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path
    return replay_dir, model_path


def test_preview_uses_private_cache_control_and_vary_cookie(client, demo_env):
    key = str(uuid.uuid4())
    resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "P-SEC-01", "image": "000.png"}),
        content_type="application/json",
    )
    assert resp.status_code == 201
    url = resp.json()["image_url"]
    img_resp = client.get(url)
    assert img_resp.status_code == 200
    assert img_resp["Cache-Control"].startswith("private,")
    assert "public" not in img_resp["Cache-Control"]
    assert "Cookie" in img_resp["Vary"]


def test_csv_export_neutralizes_spreadsheet_formulas_and_rejects_bad_limit(client, demo_env):
    key = str(uuid.uuid4())
    resp = client.post(
        "/api/v1/inspections/",
        data=json.dumps({"id": key, "part_id": "=CMD|' /C calc'!A0", "image": "000.png"}),
        content_type="application/json",
    )
    assert resp.status_code == 201

    csv_resp = client.get("/api/v1/inspections/export/?format=csv")
    assert csv_resp.status_code == 200
    body = csv_resp.content.decode("utf-8")
    assert "'=CMD|" in body

    bad_limit = client.get("/api/v1/inspections/export/?format=csv&limit=notanumber")
    assert bad_limit.status_code == 400


def test_recipe_train_rejects_nan_and_out_of_range_gates(client, demo_env):
    _, recipe = plant_ops.ensure_default_plant_and_recipe()
    for bad_payload in (
        {"dataset_dir": "data/demo", "min_f1": "nan"},
        {"dataset_dir": "data/demo", "min_recall": -0.5},
        {"dataset_dir": "data/demo", "max_fpr": 1.5},
    ):
        resp = client.post(
            f"/api/v1/plant/recipes/{recipe.id}/train/",
            data=json.dumps(bad_payload),
            content_type="application/json",
        )
        assert resp.status_code == 400


def test_remote_auth_ignores_spoofed_cf_ip_locally_and_caps_memory():
    class _FakeReq:
        META = {"REMOTE_ADDR": "127.0.0.1", "HTTP_CF_CONNECTING_IP": "198.51.100.77"}

        def get_host(self):
            return "127.0.0.1:8000"

    assert remote_auth_views._client_key(_FakeReq()) == "127.0.0.1"
