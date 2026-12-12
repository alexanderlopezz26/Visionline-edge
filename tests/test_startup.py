from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_windows_launcher_is_local_and_checks_the_normal_entry_point():
    launcher = (ROOT / "scripts/open-visionline.ps1").read_text(encoding="utf-8")
    assert "127.0.0.1:$AppPort" in launcher
    assert "manage.py', 'runserver'" in launcher
    assert "manage.py', 'migrate', '--noinput'" in launcher
    assert "pg_isready.exe" in launcher
    assert "VISIONLINE_DB_PASSWORD" in launcher
    assert "Wait-Process -Id $serverProcess.Id" in launcher
    assert "0.0.0.0" not in launcher
    assert "VISIONLINE_MODEL" in launcher
    assert "VISIONLINE_REPLAY_DIR" in launcher


def test_launcher_never_rebuilds_existing_demo_inputs():
    launcher = (ROOT / "scripts/open-visionline.ps1").read_text(encoding="utf-8")
    assert "if (-not $demoExists -and -not $modelExists)" in launcher
    assert "elseif ($demoExists -and -not $modelExists)" in launcher
    assert "The launcher will not regenerate or overwrite local images." in launcher
    assert "Remove-Item" not in launcher


def test_local_database_start_and_stop_are_idempotent():
    database = (ROOT / "scripts/local-db.ps1").read_text(encoding="utf-8")
    assert "pg_ctl.exe') -D $cluster status" in database
    assert "already running" in database
    assert "already stopped" in database


def test_double_click_launcher_targets_the_project_script():
    command = (ROOT / "ABRIR-VISIONLINE.cmd").read_text(encoding="utf-8")
    assert 'scripts\\open-visionline.ps1' in command

def test_local_database_actions_return_to_the_calling_powershell_session():
    database = (ROOT / "scripts/local-db.ps1").read_text(encoding="utf-8")
    assert "already running." in database
    assert "already stopped." in database
    assert "return" in database
    assert "exit 0" not in database

def test_launcher_uses_a_module_for_runtime_validation():
    launcher = (ROOT / "scripts/open-visionline.ps1").read_text(encoding="utf-8")
    assert "Arguments @('-m', 'visionline.launch_checks')" in launcher
    assert "Arguments @('-c'" not in launcher


def test_launch_validation_rejects_a_replay_directory_without_images(tmp_path):
    import pytest

    from visionline.launch_checks import validate_runtime

    with pytest.raises(SystemExit, match="No PNG or JPEG replay images found"):
        validate_runtime(tmp_path, tmp_path / "model.json")


def test_launch_validation_loads_the_model_after_finding_replay_image(tmp_path, monkeypatch):
    from visionline import launch_checks

    replay_root = tmp_path / "replay"
    replay_root.mkdir()
    (replay_root / "000.png").write_bytes(b"synthetic fixture")
    loaded_models = []
    monkeypatch.setattr(
        launch_checks.Detector,
        "load",
        lambda model_path: loaded_models.append(model_path),
    )

    model_path = tmp_path / "model.json"
    launch_checks.validate_runtime(replay_root, model_path)

    assert loaded_models == [model_path]
