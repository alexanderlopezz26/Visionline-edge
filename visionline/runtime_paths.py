"""Portable runtime and data directory resolution for VisionLine Edge QA."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

APP_ROOT = Path(__file__).resolve().parents[1]


def is_portable_layout(app_root: Path | None = None) -> bool:
    """Return True when running from an extracted VisionLine-Portable package."""
    root = app_root if app_root is not None else APP_ROOT
    return (root.parent / "runtime" / "python.exe").is_file()


def get_data_dir(explicit: str | Path | None = None) -> Path:
    """Resolve the mutable data directory outside the immutable portable app folder."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = (os.environ.get("VISIONLINE_DATA_DIR") or "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if is_portable_layout():
        local_app_data = (os.environ.get("LOCALAPPDATA") or "").strip()
        if local_app_data:
            return (Path(local_app_data) / "VisionLineEdgeQA").resolve()
        return (APP_ROOT.parent / "data").resolve()
    return APP_ROOT


def ensure_data_layout(data_dir: Path | None = None) -> dict[str, Path]:
    """Create the standard separated directory structure for VisionLine runtime state."""
    root = (data_dir if data_dir is not None else get_data_dir()).resolve()
    layout = {
        "root": root,
        "config": root / "config",
        "postgres": root / "postgres",
        "data": root / "data",
        "artifacts": root / "artifacts",
        "logs": root / "logs",
        "tools": root / "tools",
    }
    for path in layout.values():
        path.mkdir(parents=True, exist_ok=True)
    return layout


def is_writable_directory(path: Path) -> bool:
    """Return True if a directory exists (or can be created) and accepts file writes."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".visionline-write-{uuid4().hex}.tmp"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False
