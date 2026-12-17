"""Tests for VisionLine modernization: portable paths, DPAPI profiles, health checks, remote auth, and themes."""
from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from django.db.utils import OperationalError
from django.test import Client, override_settings

from visionline import cluster, middleware, remote_access, runtime_paths
from visionline_server import _ControlMiddleware


def test_runtime_paths_creates_separated_layout(tmp_path):
    layout = runtime_paths.ensure_data_layout(tmp_path / "vl data")
    for key in ("root", "config", "postgres", "data", "artifacts", "logs", "tools"):
        assert layout[key].is_dir()
    assert runtime_paths.is_writable_directory(layout["root"])


def test_dpapi_profiles_store_and_quarantine_unreadable(tmp_path):
    store_path = tmp_path / "config" / "postgres-profiles.dpapi"
    saved = cluster.save_profile(
        {
            "name": "Local QA",
            "host": "127.0.0.1",
            "port": "56487",
            "dbname": "visionline",
            "user": "visionline",
            "password": "synthetic-secret-value-12345",
        },
        path=store_path,
    )
    assert "password" not in saved
    assert store_path.is_file()

    active_id, profiles = cluster.list_profiles(store_path)
    assert active_id == saved["id"]
    assert len(profiles) == 1
    assert "password" not in profiles[0]

    active = cluster.get_active_profile(store_path)
    assert active is not None
    assert active["password"] == "synthetic-secret-value-12345"

    # External host without TLS must be rejected.
    with pytest.raises(ValueError, match="require TLS"):
        cluster.save_profile(
            {
                "host": "db.example.internal",
                "port": "5432",
                "dbname": "visionline",
                "user": "visionline",
                "password": "secret",
                "sslmode": "disable",
            },
            path=store_path,
        )

    # Corrupted/unreadable DPAPI file on Windows must be quarantined without silent deletion.
    if os.name == "nt":
        store_path.write_bytes(b"corrupted-ciphertext-not-dpapi")
        with pytest.raises(OSError, match="Preserved original ciphertext"):
            cluster.list_profiles(store_path)
        quarantined = list(store_path.parent.glob("postgres-profiles.dpapi.unreadable-*"))
        assert len(quarantined) == 1
        assert not store_path.exists()


def test_remote_256bit_credential_lifecycle_and_constant_time_check(tmp_path):
    created = remote_access.create_or_rotate_remote_credential(tmp_path)
    assert created["entropy_bits"] == 256
    assert len(created["credential"]) >= 40

    record = remote_access.load_remote_credential_record(tmp_path)
    assert record is not None
    assert "credential" not in record
    assert remote_access.verify_remote_credential(created["credential"], record)
    assert not remote_access.verify_remote_credential("wrong-credential", record)

    # Rotation invalidates previous credential.
    rotated = remote_access.create_or_rotate_remote_credential(tmp_path)
    record2 = remote_access.load_remote_credential_record(tmp_path)
    assert not remote_access.verify_remote_credential(created["credential"], record2)
    assert remote_access.verify_remote_credential(rotated["credential"], record2)

    # Revocation removes stored record.
    assert remote_access.revoke_remote_credential(tmp_path) is True
    assert remote_access.load_remote_credential_record(tmp_path) is None


def test_build_tunnel_launch_uses_http2_and_env_token():
    args, env = remote_access.build_tunnel_launch("cloudflared.exe", 8000, {"mode": "quick"})
    assert "--protocol" in args and "http2" in args
    assert "http://127.0.0.1:8000" in args
    assert env == {}

    args_named, env_named = remote_access.build_tunnel_launch(
        "cloudflared.exe", 8000, {"mode": "named", "token": "cf-secret-token"}
    )
    assert "cf-secret-token" not in " ".join(args_named)
    assert env_named["TUNNEL_TOKEN"] == "cf-secret-token"


@pytest.mark.django_db
def test_healthz_endpoint_reports_real_layers(tmp_path, settings):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path

    client = Client()
    resp = client.get("/healthz/")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["status"] == "operational"
    assert payload["layers"]["process_started"] is True
    assert payload["layers"]["database_reachable"] is True
    assert payload["layers"]["schema_ready"] is True
    assert payload["layers"]["vision_assets_ready"] is True
    assert payload["layers"]["cluster_operational"] is True


@pytest.mark.django_db
def test_remote_auth_gate_enforces_https_and_256bit_credential(tmp_path, settings):
    replay_dir, model_path = cluster.ensure_demo_assets(tmp_path)
    settings.REPLAY_ROOT = replay_dir
    settings.MODEL_PATH = model_path

    cred = remote_access.create_or_rotate_remote_credential(tmp_path)
    cred_record = {"hash_hex": cred["hash_hex"], "salt_hex": cred["salt_hex"]}
    host = "demo-station.trycloudflare.com"

    middleware.configure_runtime_remote(enabled=True, host=host, credential_record=cred_record)
    try:
        client = Client()

        # Plain HTTP over remote host is rejected with 426 Upgrade Required.
        resp_http = client.get("/", HTTP_HOST=host)
        assert resp_http.status_code == 426

        # HTTPS /healthz/ returns minimal non-sensitive status without auth.
        resp_health = client.get("/healthz/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_health.status_code == 200
        assert "details" not in resp_health.json()
        assert resp_health.json()["cluster_operational"] is True

        # Unauthenticated remote browser redirects to /remote-auth/.
        resp_redir = client.get("/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_redir.status_code == 302
        assert resp_redir["Location"].startswith("/remote-auth/")

        # Unauthenticated remote API returns 401 JSON.
        resp_api = client.get("/api/v1/station/status/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_api.status_code == 401

        # Wrong credential returns 401.
        resp_bad = client.post(
            "/remote-auth/",
            {"access_key": "invalid-key", "next": "/"},
            HTTP_HOST=host,
            HTTP_X_FORWARDED_PROTO="https",
        )
        assert resp_bad.status_code == 401

        # Valid 256-bit credential sets HttpOnly session cookie and grants access.
        resp_ok = client.post(
            "/remote-auth/",
            {"access_key": cred["credential"], "next": "/"},
            HTTP_HOST=host,
            HTTP_X_FORWARDED_PROTO="https",
        )
        assert resp_ok.status_code == 303
        assert middleware.REMOTE_COOKIE_NAME in resp_ok.cookies

        resp_station = client.get("/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_station.status_code == 200
        assert b"VisionLine" in resp_station.content

        resp_api_ok = client.get("/api/v1/station/status/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_api_ok.status_code == 200

        # Rotating credential invalidates existing remote session immediately.
        cred2 = remote_access.create_or_rotate_remote_credential(tmp_path)
        middleware.configure_runtime_remote(
            enabled=True,
            host=host,
            credential_record={"hash_hex": cred2["hash_hex"], "salt_hex": cred2["salt_hex"]},
        )
        resp_after_rotate = client.get("/api/v1/station/status/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        assert resp_after_rotate.status_code == 401
    finally:
        middleware.configure_runtime_remote(enabled=False)


def test_database_outage_renders_503_recovery_page():
    client = Client()
    with patch("visionline.replays.ReplayRun.objects.all", side_effect=OperationalError("pg down")):
        resp = client.get("/replays/")
    assert resp.status_code == 503
    assert b"PostgreSQL cluster unavailable" in resp.content


def test_wsgi_control_middleware_enforces_loopback_and_token():
    shutdown_called = []

    def dummy_app(_environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"ok"]

    wrapped = _ControlMiddleware(dummy_app, "secret-control-token", lambda: shutdown_called.append(True))

    captured = {}

    def start_response(status, headers):
        captured["status"] = status

    # Non-loopback or missing token is forbidden.
    wrapped({"PATH_INFO": "/__visionline_shutdown", "REQUEST_METHOD": "POST", "REMOTE_ADDR": "10.0.0.5"}, start_response)
    assert captured["status"].startswith("403")

    wrapped(
        {"PATH_INFO": "/__visionline_shutdown", "REQUEST_METHOD": "POST", "REMOTE_ADDR": "127.0.0.1", "HTTP_X_VISIONLINE_CONTROL_TOKEN": "wrong"},
        start_response,
    )
    assert captured["status"].startswith("403")

    # Remote toggle with valid token & loopback succeeds.
    import io
    body = json.dumps({"enabled": False, "host": ""}).encode("utf-8")
    wrapped(
        {
            "PATH_INFO": "/__visionline_remote",
            "REQUEST_METHOD": "POST",
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_X_VISIONLINE_CONTROL_TOKEN": "secret-control-token",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
        },
        start_response,
    )
    assert captured["status"].startswith("200")


def test_theme_switcher_and_css_explicit_theme_selectors():
    root = Path(__file__).resolve().parents[1]
    base = (root / "visionline/templates/base.html").read_text(encoding="utf-8")
    css = (root / "visionline/static/station.css").read_text(encoding="utf-8")
    assert 'data-theme-option="light"' in base
    assert 'data-theme-option="dark"' in base
    assert 'data-theme-option="system"' in base
    assert 'html[data-theme="dark"]' in css
    assert 'html[data-theme="light"]' in css
