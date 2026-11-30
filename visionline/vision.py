from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 4_000_000
SIDE = 128
PATCH = 8
FORMATS = {"PNG", "JPEG"}
PROTOCOL = "rgb-bilinear-128/mean-std-8x8/spatial-z/top-4/v1"


class InvalidImage(ValueError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def image_bytes(path: Path) -> bytes:
    with path.open("rb") as source:
        return source.read(MAX_BYTES + 1)


def decode(data: bytes, *, resize: bool = True) -> Image.Image:
    if not 0 < len(data) <= MAX_BYTES:
        raise InvalidImage("Invalid image size")
    try:
        with Image.open(io.BytesIO(data), formats=sorted(FORMATS)) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, "is_animated", False):
                raise InvalidImage("Unsupported image dimensions or frames")
            rgb = image.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise InvalidImage("Invalid PNG or JPEG") from exc
    return rgb.resize((SIDE, SIDE), Image.Resampling.BILINEAR) if resize else rgb


def image_array(data: bytes) -> np.ndarray:
    return np.asarray(decode(data), dtype=np.float64) / 255.0


def patch_features(rgb: np.ndarray, patch_size: int) -> np.ndarray:
    patches = rgb.reshape(SIDE // patch_size, patch_size, SIDE // patch_size, patch_size, 3)
    return np.concatenate((patches.mean(axis=(1, 3)), patches.std(axis=(1, 3))), axis=-1)


def features(data: bytes) -> np.ndarray:
    return patch_features(image_array(data), PATCH)


def patch_score(descriptors: np.ndarray, center: np.ndarray, scale: np.ndarray) -> float:
    residual = (descriptors - center) / scale
    patches = np.square(residual).mean(axis=-1).ravel()
    return float(np.sqrt(np.partition(patches, -4)[-4:].mean()))


def decision(score: float | None, threshold: float) -> str:
    if score is None or not math.isfinite(score):
        return "ERROR"
    return "FAIL" if score >= threshold else "PASS"


@dataclass(frozen=True)
class Detector:
    center: np.ndarray
    scale: np.ndarray
    threshold: float
    version: str

    def score(self, data: bytes) -> float:
        return patch_score(features(data), self.center, self.scale)

    @classmethod
    def load(cls, path: Path) -> Detector:
        return cls.from_bytes(path.read_bytes())

    @classmethod
    def from_bytes(cls, payload: bytes) -> Detector:
        model = json.loads(payload)
        center = np.asarray(model["center"], dtype=np.float64)
        scale = np.asarray(model["scale"], dtype=np.float64)
        threshold = float(model["threshold"])
        shape = (SIDE // PATCH, SIDE // PATCH, 6)
        if (
            model["protocol"] != PROTOCOL or center.shape != shape or scale.shape != shape
            or not np.isfinite(center).all() or not np.isfinite(scale).all()
            or (scale <= 0).any() or not math.isfinite(threshold) or threshold <= 0
        ):
            raise ValueError("Invalid frozen model")
        return cls(center, scale, threshold, digest(payload))


def fit(train: list[bytes], calibration: list[bytes], provenance: dict) -> dict:
    if len(train) < 2 or len(calibration) < 2:
        raise ValueError("Training and calibration each require two independent normals")
    bank = np.stack([features(data) for data in train])
    center = bank.mean(axis=0)
    scale = np.maximum(bank.std(axis=0), 0.035)
    detector = Detector(center, scale, 1.0, "")
    scores = [detector.score(data) for data in calibration]
    threshold = math.nextafter(max(scores), math.inf)
    return {
        "protocol": PROTOCOL,
        "center": center.tolist(),
        "scale": scale.tolist(),
        "threshold": threshold,
        "calibration_scores": scores,
        "provenance": provenance,
    }
