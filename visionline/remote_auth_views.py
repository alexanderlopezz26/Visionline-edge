"""Health check and opt-in remote access authentication views for VisionLine Edge QA."""
from __future__ import annotations

import threading
import time

from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .cluster import check_system_health
from .middleware import (
    REMOTE_COOKIE_NAME,
    REMOTE_SESSION_MAX_AGE,
    get_active_remote_credential_record,
    is_remote_request,
    is_valid_remote_session,
    issue_remote_session_cookie_value,
)
from .remote_access import verify_remote_credential

_rate_lock = threading.Lock()
_failed_attempts: dict[str, list[float]] = {}
_MAX_ATTEMPTS = 8
_WINDOW_SECONDS = 300.0
_MAX_TRACKED_KEYS = 1024


def _client_key(request) -> str:
    if is_remote_request(request):
        forwarded = (request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("REMOTE_ADDR") or "unknown").strip()
    else:
        forwarded = (request.META.get("REMOTE_ADDR") or "unknown").strip()
    return forwarded[:64]


def _prune_attempts(now: float) -> None:
    expired = [k for k, v in _failed_attempts.items() if not v or now - v[-1] >= _WINDOW_SECONDS]
    for k in expired:
        _failed_attempts.pop(k, None)
    while len(_failed_attempts) >= _MAX_TRACKED_KEYS:
        _failed_attempts.pop(next(iter(_failed_attempts)))


def _is_rate_limited(key: str) -> bool:
    now = time.monotonic()
    with _rate_lock:
        recent = [ts for ts in _failed_attempts.get(key, []) if now - ts < _WINDOW_SECONDS]
        if recent:
            _failed_attempts[key] = recent
        else:
            _failed_attempts.pop(key, None)
        return len(recent) >= _MAX_ATTEMPTS


def _record_failure(key: str) -> None:
    now = time.monotonic()
    with _rate_lock:
        _prune_attempts(now)
        recent = [ts for ts in _failed_attempts.get(key, []) if now - ts < _WINDOW_SECONDS]
        recent.append(now)
        _failed_attempts[key] = recent


def _clear_failures(key: str) -> None:
    with _rate_lock:
        _failed_attempts.pop(key, None)


@require_GET
def healthz(request):
    """Multi-layer health endpoint distinguishing process, DB, schema, vision assets, and cluster."""
    report = check_system_health()
    http_status = 200 if report["ok"] else 503
    if is_remote_request(request):
        return JsonResponse(
            {
                "status": report["status"],
                "ok": report["ok"],
                "cluster_operational": report["layers"]["cluster_operational"],
            },
            status=http_status,
        )
    return JsonResponse(report, status=http_status)


@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def remote_auth(request):
    """Authenticate an external browser session using VisionLine's 256-bit remote credential."""
    is_https = (
        request.is_secure()
        or (is_remote_request(request) and (request.META.get("HTTP_X_FORWARDED_PROTO") or "").strip().lower() == "https")
    )
    next_url = (request.POST.get("next") or request.GET.get("next") or "/").strip()
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=is_https):
        next_url = "/"

    if is_valid_remote_session(request):
        return HttpResponseRedirect(next_url)

    error_message = ""
    status_code = 200
    client_key = _client_key(request)

    if request.method == "POST":
        if _is_rate_limited(client_key):
            error_message = "Too many failed attempts. Wait 5 minutes before trying again."
            status_code = 429
        else:
            candidate = (request.POST.get("access_key") or "").strip()
            record = get_active_remote_credential_record()
            if not record:
                error_message = "Remote access is not currently configured with an active credential."
                status_code = 403
            elif verify_remote_credential(candidate, record):
                _clear_failures(client_key)
                response = HttpResponseRedirect(next_url, status=303)
                is_https = (
                    request.is_secure()
                    or (request.META.get("HTTP_X_FORWARDED_PROTO") or "").strip().lower() == "https"
                )
                response.set_cookie(
                    REMOTE_COOKIE_NAME,
                    issue_remote_session_cookie_value(str(record["hash_hex"])),
                    max_age=REMOTE_SESSION_MAX_AGE,
                    httponly=True,
                    samesite="Lax",
                    secure=is_https,
                    path="/",
                )
                return response
            else:
                _record_failure(client_key)
                error_message = "Invalid remote access credential. Copy the active key from the VisionLine launcher."
                status_code = 401

    return render(
        request,
        "remote_auth.html",
        {"next_url": next_url, "error_message": error_message},
        status=status_code,
    )


@require_POST
def remote_logout(request):
    """Clear the remote access session cookie."""
    response = HttpResponseRedirect("/remote-auth/", status=303)
    response.delete_cookie(REMOTE_COOKIE_NAME, path="/")
    return response


@require_http_methods(["GET", "POST"])
def ui_preferences(request):
    """Read or persist local UI language/theme preferences shared with the desktop launcher."""
    import json
    from .ui_prefs import VALID_LANGUAGES, get_ui_preferences, save_ui_preferences

    if request.method == "GET":
        prefs = get_ui_preferences()
        return JsonResponse(prefs)

    try:
        payload = json.loads((request.body or b"{}").decode("utf-8"))
        if not isinstance(payload, dict):
            return JsonResponse({"error": "Expected a JSON object.", "code": "invalid_json"}, status=400)
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"error": "Expected a JSON object.", "code": "invalid_json"}, status=400)

    lang = payload.get("language")
    theme = payload.get("theme")
    if lang is not None and str(lang).strip().lower() not in VALID_LANGUAGES:
        return JsonResponse({"error": "Unsupported language.", "code": "invalid_language"}, status=400)

    saved = save_ui_preferences(language=lang, theme=theme)
    response = JsonResponse(saved)
    response.set_cookie(
        "visionline_lang",
        str(saved["language"]),
        max_age=31536000,
        path="/",
        samesite="Lax",
    )
    return response
