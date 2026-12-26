"""Loopback enforcement, opt-in Cloudflare remote auth gate, and 503 DB guard."""
from __future__ import annotations

import hmac
import threading
from urllib.parse import quote

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db.utils import InterfaceError, OperationalError
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render

from .remote_access import load_remote_credential_record

REMOTE_COOKIE_NAME = "visionline_remote_session"
REMOTE_SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours

_remote_lock = threading.RLock()
_runtime_remote_state = {
    "enabled": False,
    "host": "",
    "credential_record": None,
}


def configure_runtime_remote(
    *,
    enabled: bool,
    host: str = "",
    credential_record: dict | None = None,
) -> None:
    """Update live remote tunnel host & credential hash atomically at runtime."""
    cleaned_host = (host or "").strip().lower()
    with _remote_lock:
        previous_host = _runtime_remote_state["host"]
        if previous_host and previous_host in settings.ALLOWED_HOSTS:
            settings.ALLOWED_HOSTS.remove(previous_host)
        prev_origin = f"https://{previous_host}" if previous_host else ""
        if prev_origin and prev_origin in settings.CSRF_TRUSTED_ORIGINS:
            settings.CSRF_TRUSTED_ORIGINS.remove(prev_origin)

        if enabled and cleaned_host:
            if cleaned_host not in settings.ALLOWED_HOSTS:
                settings.ALLOWED_HOSTS.append(cleaned_host)
            origin = f"https://{cleaned_host}"
            if origin not in settings.CSRF_TRUSTED_ORIGINS:
                settings.CSRF_TRUSTED_ORIGINS.append(origin)
            _runtime_remote_state["enabled"] = True
            _runtime_remote_state["host"] = cleaned_host
            _runtime_remote_state["credential_record"] = credential_record
        else:
            _runtime_remote_state["enabled"] = False
            _runtime_remote_state["host"] = ""
            _runtime_remote_state["credential_record"] = None


def get_runtime_remote_state() -> dict:
    with _remote_lock:
        return {
            "enabled": bool(_runtime_remote_state["enabled"]),
            "host": _runtime_remote_state["host"],
            "has_credential": bool(_runtime_remote_state["credential_record"]),
        }


def get_active_remote_credential_record() -> dict | None:
    with _remote_lock:
        if _runtime_remote_state["credential_record"]:
            return dict(_runtime_remote_state["credential_record"])
    return load_remote_credential_record()


def _signer() -> TimestampSigner:
    return TimestampSigner(salt="visionline.remote.session.v1")


def issue_remote_session_cookie_value(credential_hash: str) -> str:
    return _signer().sign(credential_hash)


def is_valid_remote_session(request) -> bool:
    cookie = (request.COOKIES.get(REMOTE_COOKIE_NAME) or "").strip()
    if not cookie:
        return False
    record = get_active_remote_credential_record()
    if not record or not record.get("hash_hex"):
        return False
    try:
        signed_hash = _signer().unsign(cookie, max_age=REMOTE_SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return False
    return hmac.compare_digest(str(signed_hash), str(record["hash_hex"]))


def is_remote_request(request) -> bool:
    host = request.get_host().split(":", 1)[0].strip().lower()
    if host in {"localhost", "127.0.0.1", "[::1]", "::1"}:
        return False
    with _remote_lock:
        if _runtime_remote_state["enabled"] and host == _runtime_remote_state["host"]:
            return True
    env_host = (getattr(settings, "VISIONLINE_REMOTE_HOST", "") or "").strip().lower()
    return bool(env_host and host == env_host)


def _apply_security_headers(response):
    response.setdefault("Cache-Control", "no-store")
    response["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.setdefault("Referrer-Policy", "same-origin")
    response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    return response


class loopback_only:
    """Enforce loopback origin (in local mode), opt-in remote auth gate, CSP headers, and 503 DB guard."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        web_mode = getattr(settings, "VISIONLINE_DEPLOYMENT_MODE", "local") == "web"
        if not web_mode and request.META.get("REMOTE_ADDR") not in {"127.0.0.1", "::1"}:
            return _apply_security_headers(HttpResponse(status=403))

        remote = False
        try:
            remote = is_remote_request(request)
        except Exception:
            remote = False

        if remote:
            path = request.path
            # Require HTTPS on remote access (Cloudflare terminates TLS and sets X-Forwarded-Proto).
            forwarded_proto = (request.META.get("HTTP_X_FORWARDED_PROTO") or "").strip().lower()
            if not (request.is_secure() or forwarded_proto == "https" or getattr(settings, "VISIONLINE_ALLOW_INSECURE_REMOTE_TEST", False)):
                return _apply_security_headers(
                    HttpResponse("HTTPS is required for remote access.", status=426)
                )

            exempt = (
                path == "/healthz/"
                or path == "/readyz/"
                or path == "/remote-auth/"
                or path == "/remote-auth/logout/"
                or path.startswith(settings.STATIC_URL)
            )
            if not exempt and not is_valid_remote_session(request):
                if path.startswith("/api/"):
                    return _apply_security_headers(
                        JsonResponse({"error": "Remote authentication required."}, status=401)
                    )
                next_url = quote(request.get_full_path(), safe="/?=&")
                return _apply_security_headers(HttpResponseRedirect(f"/remote-auth/?next={next_url}"))

        response = self.get_response(request)
        return _apply_security_headers(response)

    def process_exception(self, request, exception):
        if isinstance(exception, (OperationalError, InterfaceError)):
            from .ui_prefs import resolve_request_language

            lang = resolve_request_language(request)
            if request.path.startswith("/api/") or request.path == "/healthz/":
                msg = (
                    "El clúster local de PostgreSQL no está disponible en este momento. Revisa el lanzador de VisionLine."
                    if lang == "es"
                    else "The local PostgreSQL cluster is currently unavailable. Check the VisionLine launcher."
                )
                return _apply_security_headers(
                    JsonResponse(
                        {
                            "status": "unavailable",
                            "code": "database_unavailable",
                            "error": msg,
                        },
                        status=503,
                    )
                )
            return _apply_security_headers(
                render(request, "database_unavailable.html", {"ui_lang": lang}, status=503)
            )
        return None
