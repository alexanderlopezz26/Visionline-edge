"""Validate local replay inputs and the frozen model before starting VisionLine."""

from pathlib import Path

from .settings import MODEL_PATH, REPLAY_ROOT
from .vision import Detector


def validate_runtime(
    replay_root: Path = REPLAY_ROOT,
    model_path: Path = MODEL_PATH,
) -> None:
    if not replay_root.is_dir():
        raise SystemExit(f"Replay directory does not exist: {replay_root}")

    image_extensions = {".png", ".jpg", ".jpeg"}
    replay_images = [
        path
        for path in replay_root.iterdir()
        if path.is_file() and path.suffix.lower() in image_extensions
    ]
    if not replay_images:
        raise SystemExit(f"No PNG or JPEG replay images found in {replay_root}.")

    Detector.load(model_path)


def main() -> None:
    validate_runtime()


if __name__ == "__main__":
    main()
