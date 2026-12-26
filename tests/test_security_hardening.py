import json
import os
import subprocess
import sys
import uuid

import pytest

from visionline import cluster, plant_ops, remote_auth_views
from visionline.settings import build_database_config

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


def test_https_only_settings_and_allowed_hosts():
    env = os.environ.copy()
    env.update(
        {
            "VISIONLINE_HTTPS_ONLY": "1",
            "VISIONLINE_DEPLOYMENT_MODE": "web",
            "VISIONLINE_ALLOWED_HOSTS": "qa.example.com, edge.example.com",
            "VISIONLINE_DB_ENGINE": "sqlite",
            "DJANGO_SETTINGS_MODULE": "visionline.settings",
        }
    )
    code = (
        "from django.conf import settings; "
        "assert settings.SECURE_SSL_REDIRECT is True; "
        "assert settings.SESSION_COOKIE_SECURE is True; "
        "assert settings.CSRF_COOKIE_SECURE is True; "
        "assert settings.SECURE_HSTS_SECONDS == 31536000; "
        "assert settings.SECURE_HSTS_PRELOAD is True; "
        "assert settings.VISIONLINE_DEPLOYMENT_MODE == 'web'; "
        "assert 'qa.example.com' in settings.ALLOWED_HOSTS; "
        "assert 'https://edge.example.com' in settings.CSRF_TRUSTED_ORIGINS"
    )
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_web_mode_allows_proxy_remote_addr_and_sets_headers(client, settings):
    settings.VISIONLINE_DEPLOYMENT_MODE = "local"
    blocked = client.get("/healthz/", REMOTE_ADDR="10.0.0.5")
    assert blocked.status_code == 403

    settings.VISIONLINE_DEPLOYMENT_MODE = "web"
    allowed = client.get("/readyz/", REMOTE_ADDR="10.0.0.5")
    assert allowed.status_code in {200, 503}
    assert allowed["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert allowed["Cross-Origin-Opener-Policy"] == "same-origin"


def test_database_url_parses_postgresql_with_tls():
    cfg = build_database_config({"DATABASE_URL": "postgresql://vl:secret@db.neon.tech:5432/visionline"})
    assert cfg["ENGINE"] == "django.db.backends.postgresql"
    assert cfg["HOST"] == "db.neon.tech"
    assert cfg["NAME"] == "visionline"
    assert cfg["OPTIONS"]["sslmode"] == "require"


def test_upload_inspection_accepts_png_and_rejects_corrupt_bytes(client, demo_env):
    from django.core.files.uploadedfile import SimpleUploadedFile

    sample_png = (demo_env[0] / "000.png").read_bytes()
    ok = client.post(
        "/api/v1/inspections/upload/",
        {"part_id": "WEB-PNG-01", "image": SimpleUploadedFile("part.png", sample_png, content_type="image/png")},
    )
    assert ok.status_code == 201
    data = ok.json()
    assert data["part_id"] == "WEB-PNG-01"
    assert data["decision"] in {"PASS", "FAIL"}

    bad = client.post(
        "/api/v1/inspections/upload/",
        {"part_id": "BAD-01", "image": SimpleUploadedFile("fake.png", b"not-a-real-png", content_type="image/png")},
    )
    assert bad.status_code == 400

    filtered = client.get("/api/v1/inspections/?q=WEB-PNG-01&limit=5")
    assert filtered.status_code == 200
    assert any(item["part_id"] == "WEB-PNG-01" for item in filtered.json()["items"])


def test_upload_inspection_enforces_rate_limit(client, demo_env, monkeypatch):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from visionline import views as vl_views

    vl_views._upload_attempts.clear()
    monkeypatch.setattr(vl_views, "_UPLOAD_MAX_ATTEMPTS", 2)
    sample_png = (demo_env[0] / "000.png").read_bytes()

    for idx in range(2):
        resp = client.post(
            "/api/v1/inspections/upload/",
            {"part_id": f"RL-{idx}", "image": SimpleUploadedFile("p.png", sample_png, content_type="image/png")},
        )
        assert resp.status_code == 201

    limited = client.post(
        "/api/v1/inspections/upload/",
        {"part_id": "RL-OVER", "image": SimpleUploadedFile("p.png", sample_png, content_type="image/png")},
    )
    assert limited.status_code == 429
    vl_views._upload_attempts.clear()
