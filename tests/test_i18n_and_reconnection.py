import json
import subprocess
from pathlib import Path

import pytest

import visionline_server


def test_visionline_i18n_dictionary_parity_and_non_empty():
    repo_root = Path(__file__).resolve().parent.parent
    script = (
        "const fs=require('fs'), vm=require('vm');"
        "const ctx={window:{localStorage:{getItem:()=>null,setItem:()=>{}}},"
        "localStorage:{getItem:()=>null,setItem:()=>{}},"
        "document:{cookie:'',documentElement:{dataset:{}},addEventListener:()=>{},dispatchEvent:()=>{}},"
        "CustomEvent:function(n,o){return {type:n,detail:o&&o.detail};}};"
        "vm.runInNewContext(fs.readFileSync('visionline/static/i18n.js','utf8'), ctx);"
        "const {DICT, PHRASE_MAP} = ctx.window.VisionLineI18n;"
        "console.log(JSON.stringify({en:Object.keys(DICT.en).sort(),es:Object.keys(DICT.es).sort(),"
        "enEmpty:Object.entries(DICT.en).filter(([,v])=>!String(v).trim()).map(([k])=>k),"
        "esEmpty:Object.entries(DICT.es).filter(([,v])=>!String(v).trim()).map(([k])=>k),"
        "phraseCount:Object.keys(PHRASE_MAP).length}));"
    )
    proc = subprocess.run(["node", "-e", script], cwd=repo_root, capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)
    assert data["en"] == data["es"]
    assert data["enEmpty"] == []
    assert data["esEmpty"] == []
    assert data["phraseCount"] >= 50


def test_base_template_has_dropdown_selectors_and_icon():
    repo_root = Path(__file__).resolve().parent.parent
    base = (repo_root / "visionline" / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'id="lang-select"' in base
    assert 'id="theme-select"' in base
    assert 'favicon.png' in base
    assert 'i18n.js' in base
    assert (repo_root / "launcher" / "VisionLine.ico").is_file()
    assert (repo_root / "visionline" / "static" / "favicon.png").is_file()


def test_wait_for_cluster_ready_retries_transient_errors(tmp_path, monkeypatch):
    calls = {"probe": 0, "sleeps": [], "ensure": 0}
    monkeypatch.setattr(
        visionline_server,
        "ensure_managed_local_postgres",
        lambda _root: calls.__setitem__("ensure", calls["ensure"] + 1),
    )

    def flaky_probe():
        calls["probe"] += 1
        if calls["probe"] < 3:
            raise RuntimeError("the database system is starting up")

    ok = visionline_server.wait_for_cluster_ready(
        tmp_path, flaky_probe, max_attempts=4, base_delay=0.05, sleep_fn=lambda d: calls["sleeps"].append(d)
    )
    assert ok is True
    assert calls["probe"] == 3
    assert calls["ensure"] == 1
    assert len(calls["sleeps"]) == 2


def test_wait_for_cluster_ready_does_not_retry_auth_failure(tmp_path):
    calls = {"probe": 0}

    def bad_auth():
        calls["probe"] += 1
        raise RuntimeError("password authentication failed for user visionline")

    with pytest.raises(RuntimeError, match="password authentication failed"):
        visionline_server.wait_for_cluster_ready(
            tmp_path, bad_auth, max_attempts=4, base_delay=0.05, sleep_fn=lambda _d: None
        )
    assert calls["probe"] == 1


def test_all_templates_have_spanish_translations_and_no_duplicate_keys():
    import html
    import re

    repo_root = Path(__file__).resolve().parent.parent
    i18n_src = (repo_root / "visionline" / "static" / "i18n.js").read_text(encoding="utf-8")
    pm_block = i18n_src.split("const PHRASE_MAP = {", 1)[1].split("};", 1)[0]
    keys = re.findall(r'^\s*"([^"]+)"\s*:', pm_block, re.M)
    assert len(keys) == len(set(keys)), "Duplicate keys found in PHRASE_MAP"

    allowlist = {
        "VisionLine",
        "VisionLine Edge QA",
        "EDGE QA",
        "English",
        "Español",
        "SKU",
        "ERROR",
        "HTTP 403",
        "HTTP 404",
        "HTTP 500",
        "F1 / Recall / FPR",
        "selector.language.aria",
        "selector.theme.aria",
    }

    pure_texts: set[str] = set()
    for tpl in sorted((repo_root / "visionline" / "templates").rglob("*.html")):
        raw = tpl.read_text(encoding="utf-8")
        cleaned = re.sub(r"\{#.*?#\}", " ", raw, flags=re.S)
        cleaned = re.sub(r"\{%\s*if\s+ui_lang\s*==\s*['\"]es['\"]\s*%\}.*?\{%\s*else\s*%\}", " ", cleaned, flags=re.S)
        cleaned = re.sub(r"\{%.*?%\}", "\n", cleaned, flags=re.S)
        cleaned = re.sub(r"\{\{.*?\}\}", "{VAR}", cleaned, flags=re.S)
        for m in re.finditer(r'(?:title|placeholder|aria-label)="([^"]+)"', cleaned):
            val = html.unescape(" ".join(m.group(1).split()))
            if val and "{VAR}" not in val:
                pure_texts.add(val)
        no_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", cleaned, flags=re.S | re.I)
        for part in re.split(r"<[^>]+>", no_script):
            for seg in part.splitlines():
                val = html.unescape(" ".join(seg.split()))
                if val and "{VAR}" not in val and re.search(r"[A-Za-z]{2,}", val):
                    pure_texts.add(val)

    candidates = sorted(t for t in pure_texts if t not in allowlist)
    script = (
        "const fs=require('fs'), vm=require('vm');"
        "const ctx={window:{localStorage:{getItem:()=>null,setItem:()=>{}}},"
        "localStorage:{getItem:()=>null,setItem:()=>{}},"
        "document:{cookie:'',documentElement:{dataset:{}},addEventListener:()=>{},dispatchEvent:()=>{}},"
        "CustomEvent:function(n,o){return {type:n,detail:o&&o.detail};}};"
        "vm.runInNewContext(fs.readFileSync('visionline/static/i18n.js','utf8'), ctx);"
        "const arr=" + json.dumps(candidates) + ";"
        "const missing=arr.filter(s => ctx.window.VisionLineI18n.translateText(s, 'es') === s);"
        "console.log(JSON.stringify(missing));"
    )
    proc = subprocess.run(["node", "-e", script], cwd=repo_root, capture_output=True, text=True, check=True)
    missing = json.loads(proc.stdout)
    assert missing == [], f"Untranslated template strings in ES: {missing}"


def test_dynamic_station_plant_and_error_strings_translate_to_spanish():
    repo_root = Path(__file__).resolve().parent.parent
    samples = [
        "Page 2 of 5",
        "3 of 10 images processed",
        "Attempts: 2",
        "Inspection PART-001 was recorded as PASS using source image good_001.png.",
        "Model v2.1 passed validation gate and is ready to deploy.",
        "Rolled back active recipe to validated model v2.0.",
        "Station request failed (HTTP 503).",
        "Active recipe switched without restarting the station.",
        "Plant profile saved.",
        "Inspection recipe created.",
        "Inspection zones saved to active recipe.",
        "PostgreSQL cluster unavailable",
        "Cluster Unavailable for VisionLine Edge QA",
        "Access denied — VisionLine Edge QA",
        "Page not found — VisionLine Edge QA",
        "Server error — VisionLine Edge QA",
    ]
    script = (
        "const fs=require('fs'), vm=require('vm');"
        "const ctx={window:{localStorage:{getItem:()=>null,setItem:()=>{}}},"
        "localStorage:{getItem:()=>null,setItem:()=>{}},"
        "document:{cookie:'',documentElement:{dataset:{}},addEventListener:()=>{},dispatchEvent:()=>{}},"
        "CustomEvent:function(n,o){return {type:n,detail:o&&o.detail};}};"
        "vm.runInNewContext(fs.readFileSync('visionline/static/i18n.js','utf8'), ctx);"
        "const arr=" + json.dumps(samples) + ";"
        "const missing=arr.filter(s => ctx.window.VisionLineI18n.translateText(s, 'es') === s);"
        "console.log(JSON.stringify(missing));"
    )
    proc = subprocess.run(["node", "-e", script], cwd=repo_root, capture_output=True, text=True, check=True)
    missing = json.loads(proc.stdout)
    assert missing == [], f"Untranslated dynamic/error strings: {missing}"


def test_ui_preferences_persistence_and_503_cluster_unavailable_localization(client, tmp_path, monkeypatch):
    from django.db.utils import OperationalError
    from django.test import RequestFactory

    from visionline.middleware import loopback_only
    from visionline.ui_prefs import get_ui_preferences, save_ui_preferences

    monkeypatch.setenv("VISIONLINE_DATA_DIR", str(tmp_path))

    save_ui_preferences(language="es", theme="dark")
    prefs = get_ui_preferences()
    assert prefs["language"] == "es"
    assert prefs["theme"] == "dark"
    assert (tmp_path / "config" / "ui-preferences.json").is_file()

    resp = client.post(
        "/api/v1/ui-preferences/",
        data=json.dumps({"language": "es", "theme": "dark"}),
        content_type="application/json",
        REMOTE_ADDR="127.0.0.1",
    )
    assert resp.status_code == 200
    assert resp.json()["language"] == "es"

    mw = loopback_only(lambda req: None)
    rf = RequestFactory()
    html_req = rf.get("/", REMOTE_ADDR="127.0.0.1")
    html_resp = mw.process_exception(html_req, OperationalError("connection refused"))
    assert html_resp.status_code == 503
    html_text = html_resp.content.decode("utf-8")
    assert 'lang="es"' in html_text
    assert "Clúster PostgreSQL no disponible" in html_text

    api_req = rf.get("/api/v1/station/status/", REMOTE_ADDR="127.0.0.1")
    api_resp = mw.process_exception(api_req, OperationalError("connection refused"))
    assert api_resp.status_code == 503
    api_body = json.loads(api_resp.content.decode("utf-8"))
    assert api_body["code"] == "database_unavailable"
    assert "clúster local de PostgreSQL no está disponible" in api_body["error"]


def test_launcher_source_uses_localized_strings_for_all_dialogs():
    repo_root = Path(__file__).resolve().parent.parent
    src = (repo_root / "launcher" / "Program.cs").read_text(encoding="utf-8")
    assert "LauncherUiPrefs.DetectOsDefault()" in src
    assert "SyncUiPreferences(" in src
    assert 'LauncherUiPrefs.T("PostgreSQL Cluster & Profiles"' in src
    assert 'LauncherUiPrefs.T("Remote Access (Cloudflare Quick Tunnel)"' in src
    assert 'LauncherUiPrefs.T("Station connection interrupted"' in src
    assert 'LauncherUiPrefs.T("VisionLine Station & Cluster Status"' in src
    assert 'LauncherUiPrefs.T("VisionLine System Diagnostics"' in src
    assert "args.HttpStatusCode > 0" in src

    remote_src = (repo_root / "visionline" / "remote_access.py").read_text(encoding="utf-8")
    assert 'env.pop("PSModulePath", None)' in remote_src
    assert 'shutil.which("pwsh")' in remote_src
