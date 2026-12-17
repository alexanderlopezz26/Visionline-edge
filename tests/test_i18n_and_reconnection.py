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
