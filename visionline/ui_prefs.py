"""Persistent local UI preferences (language and theme) shared with the desktop launcher.

Stored in <VISIONLINE_DATA_DIR>/config/ui-preferences.json so that the Windows tray launcher,
native dialogs, WebView2 UI, and HTTP 503 cluster-unavailable screens stay synchronized even
when PostgreSQL is unreachable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .runtime_paths import get_data_dir

VALID_LANGUAGES = {"en", "es"}
VALID_THEMES = {"system", "light", "dark"}


def normalize_language(value: str | None) -> str:
    return "es" if str(value or "").strip().lower() == "es" else "en"


def normalize_theme(value: str | None) -> str:
    v = str(value or "").strip().lower()
    if v in {"light", "dark"}:
        return v
    return "system"


def _prefs_path() -> Path:
    return get_data_dir() / "config" / "ui-preferences.json"


def _read_raw(path: Path) -> dict:
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def get_ui_preferences() -> dict[str, str | bool]:
    path = _prefs_path()
    raw = _read_raw(path)
    return {
        "language": normalize_language(raw.get("language")),
        "theme": normalize_theme(raw.get("theme")),
        "persisted": bool(raw),
    }


def save_ui_preferences(*, language: str | None = None, theme: str | None = None) -> dict[str, str | bool]:
    path = _prefs_path()
    raw = _read_raw(path)
    cur_lang = normalize_language(raw.get("language"))
    cur_theme = normalize_theme(raw.get("theme"))

    raw["language"] = normalize_language(language) if language is not None else cur_lang
    raw["theme"] = normalize_theme(theme) if theme is not None else cur_theme

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass

    return get_ui_preferences()


def resolve_request_language(request) -> str:
    prefs = get_ui_preferences()
    if prefs["persisted"]:
        return str(prefs["language"])
    cookie_lang = (request.COOKIES.get("visionline_lang") or "").strip().lower()
    if cookie_lang in VALID_LANGUAGES:
        return cookie_lang
    accept = (request.META.get("HTTP_ACCEPT_LANGUAGE") or "").lower()
    if accept.startswith("es"):
        return "es"
    return "en"


def ui_preferences_context(request) -> dict[str, str]:
    prefs = get_ui_preferences()
    lang = str(prefs["language"])
    if not prefs["persisted"]:
        cookie_lang = (request.COOKIES.get("visionline_lang") or "").strip().lower()
        if cookie_lang in VALID_LANGUAGES:
            lang = cookie_lang
    return {
        "ui_lang": lang,
        "ui_theme": str(prefs["theme"]),
        "ui_prefs_persisted": "1" if prefs["persisted"] else "0",
    }
