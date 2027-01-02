"""Production-grade local/portable Waitress WSGI server and launcher CLI bridge for VisionLine Edge QA."""
from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import random
import secrets
import signal
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from visionline.cluster import (  # noqa: E402
    delete_profile,
    detect_local_postgres,
    ensure_demo_assets,
    ensure_managed_local_postgres,
    get_active_profile,
    list_profiles,
    load_or_create_local_secret_key,
    save_profile,
    set_active_profile,
    stop_managed_local_postgres,
    test_connection,
)
from visionline.remote_access import (  # noqa: E402
    clear_tunnel_config,
    create_or_rotate_remote_credential,
    discover_cloudflared,
    load_remote_credential_record,
    load_tunnel_config,
    revoke_remote_credential,
    save_tunnel_config,
    verify_cloudflared_signature,
)
from visionline.runtime_paths import (  # noqa: E402
    ensure_data_layout,
    get_data_dir,
    is_writable_directory,
)


def _apply_runtime_environment(data_dir: Path, *, remote_host: str = "") -> dict[str, Path]:
    """Populate environment variables from saved local profiles without overriding explicit env."""
    layout = ensure_data_layout(data_dir)
    os.environ["VISIONLINE_DATA_DIR"] = str(layout["root"])
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "visionline.settings")

    if not os.environ.get("VISIONLINE_SECRET"):
        os.environ["VISIONLINE_SECRET"] = load_or_create_local_secret_key(layout["root"])

    active_profile = None
    if not os.environ.get("VISIONLINE_DB_PASSWORD"):
        profiles_path = layout["root"] / "config" / "postgres-profiles.dpapi"
        try:
            active_profile = get_active_profile(profiles_path)
            os.environ.pop("VISIONLINE_DB_PROFILE_QUARANTINED", None)
        except OSError as exc:
            active_profile = None
            os.environ["VISIONLINE_DB_PROFILE_QUARANTINED"] = "1"
            logging.getLogger("visionline.server").warning(
                "DPAPI PostgreSQL profile could not be decrypted and was quarantined: %s",
                type(exc).__name__,
            )
        if active_profile is None or active_profile.get("managed_local"):
            try:
                managed = ensure_managed_local_postgres(layout["root"])
                if managed is not None:
                    active_profile = managed
            except Exception as exc:
                logging.getLogger("visionline.server").warning(
                    "Managed local PostgreSQL setup skipped/failed: %s", type(exc).__name__,
                )
        if active_profile:
            os.environ["VISIONLINE_DB_HOST"] = active_profile["host"]
            os.environ["VISIONLINE_DB_PORT"] = active_profile["port"]
            os.environ["VISIONLINE_DB_NAME"] = active_profile["dbname"]
            os.environ["VISIONLINE_DB_USER"] = active_profile["user"]
            os.environ["VISIONLINE_DB_PASSWORD"] = active_profile["password"]
            os.environ["VISIONLINE_DB_SSLMODE"] = active_profile.get("sslmode", "prefer")
            if active_profile.get("sslrootcert"):
                os.environ["VISIONLINE_DB_SSLROOTCERT"] = active_profile["sslrootcert"]

    if not os.environ.get("VISIONLINE_REPLAY_DIR") and not os.environ.get("VISIONLINE_MODEL"):
        replay_dir, model_path = ensure_demo_assets(layout["root"])
        os.environ["VISIONLINE_REPLAY_DIR"] = str(replay_dir)
        os.environ["VISIONLINE_MODEL"] = str(model_path)

    if remote_host:
        os.environ["VISIONLINE_REMOTE_HOST"] = remote_host

    return layout


class _ControlMiddleware:
    """Intercepts authenticated loopback-only launcher control requests (shutdown + live remote toggle)."""

    def __init__(self, app, token: str, trigger_shutdown):
        self.app = app
        self.token = token
        self.trigger_shutdown = trigger_shutdown

    def _authorized_loopback(self, environ) -> bool:
        remote_addr = (environ.get("REMOTE_ADDR") or "").strip()
        provided = (environ.get("HTTP_X_VISIONLINE_CONTROL_TOKEN") or "").strip()
        return remote_addr in {"127.0.0.1", "::1"} and bool(self.token) and hmac.compare_digest(provided, self.token)

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO")
        method = environ.get("REQUEST_METHOD")

        if path == "/__visionline_shutdown" and method == "POST":
            if self._authorized_loopback(environ):
                start_response("200 OK", [("Content-Type", "application/json")])
                threading.Timer(0.15, self.trigger_shutdown).start()
                return [b'{"status":"stopping"}']
            start_response("403 Forbidden", [("Content-Type", "application/json")])
            return [b'{"error":"forbidden"}']

        if path == "/__visionline_remote" and method == "POST":
            if not self._authorized_loopback(environ):
                start_response("403 Forbidden", [("Content-Type", "application/json")])
                return [b'{"error":"forbidden"}']
            try:
                length = int(environ.get("CONTENT_LENGTH") or "0")
                raw = environ["wsgi.input"].read(min(length, 8192)) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                from visionline.middleware import configure_runtime_remote

                enabled = bool(payload.get("enabled", False))
                host = str(payload.get("host") or "").strip().lower()
                cred = payload.get("credential_record")
                configure_runtime_remote(enabled=enabled, host=host, credential_record=cred)
                body = json.dumps({"status": "ok", "enabled": enabled, "host": host}).encode("utf-8")
                start_response("200 OK", [("Content-Type", "application/json")])
                return [body]
            except Exception as exc:
                body = json.dumps({"error": str(exc)}).encode("utf-8")
                start_response("400 Bad Request", [("Content-Type", "application/json")])
                return [body]

        return self.app(environ, start_response)


def _is_transient_cluster_error(exc: Exception) -> bool:
    text = str(exc).lower()
    non_transient = (
        "password authentication failed",
        "authentication failed",
        "does not exist",
        "permission denied",
        "ssl is required",
        "no pg_hba.conf entry",
    )
    if any(tok in text for tok in non_transient):
        return False
    transient = (
        "starting up",
        "in recovery mode",
        "connection refused",
        "could not connect",
        "connection failed",
        "timeout",
        "timed out",
        "server closed the connection",
        "connection reset",
    )
    return any(tok in text for tok in transient) or exc.__class__.__name__ == "OperationalError"


def wait_for_cluster_ready(
    data_dir: Path,
    probe_fn,
    *,
    max_attempts: int = 5,
    base_delay: float = 0.6,
    sleep_fn=time.sleep,
) -> bool:
    """Retry transient local cluster startup errors with exponential backoff and jitter."""
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        try:
            probe_fn()
            return True
        except Exception as exc:
            if attempt + 1 >= attempts or not _is_transient_cluster_error(exc):
                raise
            if attempt == 0:
                try:
                    ensure_managed_local_postgres(data_dir)
                except Exception:
                    pass
            delay = base_delay * (2 ** attempt) + random.uniform(0.0, 0.25)
            sleep_fn(delay)
    return False


def _run_server(args) -> int:
    data_dir = get_data_dir(args.data_dir)
    early_layout = ensure_data_layout(data_dir)
    log_file = early_layout["logs"] / "visionline-server.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
    )
    layout = _apply_runtime_environment(data_dir, remote_host=args.remote_host or "")

    import django
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application

    django.setup()

    try:
        from django.db import connections
        # Only retry with exponential backoff when a database profile/password is configured.
        attempts = 5 if os.environ.get("VISIONLINE_DB_PASSWORD") else 1
        wait_for_cluster_ready(
            layout["root"],
            lambda: connections["default"].ensure_connection(),
            max_attempts=attempts,
            base_delay=0.6,
        )
        call_command("migrate", "--noinput", verbosity=0)
    except Exception as exc:
        logging.getLogger("visionline.server").warning("Migration check deferred: %s", type(exc).__name__)

    from waitress.server import create_server

    control_token = args.control_token or secrets.token_urlsafe(24)
    django_app = get_wsgi_application()

    server_holder = {}

    def trigger_shutdown():
        srv = server_holder.get("server")
        if srv is not None:
            srv.close()
        os._exit(0)

    wsgi_app = _ControlMiddleware(django_app, control_token, trigger_shutdown)
    server = create_server(
        wsgi_app,
        host="127.0.0.1",
        port=int(args.port),
        threads=6,
        channel_timeout=30,
        ident="VisionLine",
        trusted_proxy="127.0.0.1",
        trusted_proxy_count=1,
        trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"},
    )
    server_holder["server"] = server

    def _sig_handler(_signum, _frame):
        trigger_shutdown()

    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    try:
        server.run()
    except OSError:
        pass
    return 0


def _print_json(obj: dict) -> int:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


def _run_diagnostics(data_dir: Path) -> dict:
    layout = ensure_data_layout(data_dir)
    pg_info = detect_local_postgres()
    profiles_path = layout["root"] / "config" / "postgres-profiles.dpapi"
    active_id = ""
    profiles = []
    profile_error = ""
    try:
        active_id, profiles = list_profiles(profiles_path)
    except OSError as exc:
        profile_error = str(exc)

    cloudflared_path = discover_cloudflared(BASE_DIR, layout["root"])
    cloudflared_signed = bool(cloudflared_path and verify_cloudflared_signature(Path(cloudflared_path)))
    cred_record = load_remote_credential_record(layout["root"])
    tunnel_cfg = load_tunnel_config(layout["root"] / "config" / "cloudflare-tunnel.dpapi")

    return {
        "data_dir": str(layout["root"]),
        "data_dir_writable": is_writable_directory(layout["root"]),
        "postgres": pg_info,
        "active_profile_id": active_id,
        "profiles": profiles,
        "profile_error": profile_error,
        "cloudflared_path": cloudflared_path,
        "cloudflared_signed": cloudflared_signed,
        "remote_credential_configured": bool(cred_record),
        "remote_credential_created_at": cred_record.get("created_at", "") if cred_record else "",
        "tunnel": tunnel_cfg,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VisionLine Edge QA Portable Server & CLI Bridge")
    parser.add_argument("--data-dir", default="", help="Persistent data directory outside app folder")
    parser.add_argument("--port", type=int, default=8000, help="Loopback HTTP port")
    parser.add_argument("--control-token", default="", help="Loopback control token for launcher")
    parser.add_argument("--remote-host", default="", help="Opt-in Cloudflare remote hostname")

    # Launcher bridge subcommands
    parser.add_argument("--diagnostics-json", action="store_true")
    parser.add_argument("--detect-postgres", action="store_true")
    parser.add_argument("--ensure-managed-postgres", action="store_true")
    parser.add_argument("--stop-managed-postgres", action="store_true")
    parser.add_argument("--list-profiles", action="store_true")
    parser.add_argument("--save-profile-json", action="store_true")
    parser.add_argument("--test-profile-json", action="store_true")
    parser.add_argument("--activate-profile", default="")
    parser.add_argument("--delete-profile", default="")
    parser.add_argument("--remote-rotate-credential", action="store_true")
    parser.add_argument("--remote-revoke-credential", action="store_true")
    parser.add_argument("--remote-save-config-json", action="store_true")
    parser.add_argument("--remote-clear-config", action="store_true")
    parser.add_argument("--discover-cloudflared", action="store_true")

    args = parser.parse_args(argv)
    data_dir = get_data_dir(args.data_dir)
    ensure_data_layout(data_dir)
    profiles_path = data_dir / "config" / "postgres-profiles.dpapi"

    if args.diagnostics_json:
        return _print_json(_run_diagnostics(data_dir))
    if args.detect_postgres:
        return _print_json(detect_local_postgres())
    if args.ensure_managed_postgres:
        try:
            profile = ensure_managed_local_postgres(data_dir)
            if profile is None:
                return _print_json({"ok": False, "error": "PostgreSQL binaries were not found on this machine."})
            sanitized = {k: v for k, v in profile.items() if k != "password"}
            return _print_json({"ok": True, "profile": sanitized})
        except Exception as exc:
            return _print_json({"ok": False, "error": str(exc)})
    if args.stop_managed_postgres:
        stopped = stop_managed_local_postgres(data_dir)
        return _print_json({"ok": True, "stopped": stopped})
    if args.list_profiles:
        active_id, profiles = list_profiles(profiles_path)
        return _print_json({"active_id": active_id, "profiles": profiles})
    if args.test_profile_json:
        payload = json.loads(sys.stdin.read() or "{}")
        return _print_json(test_connection(payload))
    if args.save_profile_json:
        payload = json.loads(sys.stdin.read() or "{}")
        saved = save_profile(payload, set_active=True, path=profiles_path)
        return _print_json({"ok": True, "profile": saved})
    if args.activate_profile:
        ok = set_active_profile(args.activate_profile, path=profiles_path)
        return _print_json({"ok": ok})
    if args.delete_profile:
        ok = delete_profile(args.delete_profile, path=profiles_path)
        return _print_json({"ok": ok})
    if args.remote_rotate_credential:
        return _print_json(create_or_rotate_remote_credential(data_dir))
    if args.remote_revoke_credential:
        revoked = revoke_remote_credential(data_dir)
        return _print_json({"ok": True, "revoked": revoked})
    if args.remote_save_config_json:
        payload = json.loads(sys.stdin.read() or "{}")
        saved = save_tunnel_config(payload, data_dir / "config" / "cloudflare-tunnel.dpapi")
        return _print_json({"ok": True, "config": saved})
    if args.remote_clear_config:
        clear_tunnel_config(data_dir / "config" / "cloudflare-tunnel.dpapi")
        return _print_json({"ok": True})
    if args.discover_cloudflared:
        exe = discover_cloudflared(BASE_DIR, data_dir)
        signed = bool(exe and verify_cloudflared_signature(Path(exe)))
        return _print_json({"path": exe, "signed": signed})

    return _run_server(args)


if __name__ == "__main__":
    raise SystemExit(main())
