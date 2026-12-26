from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 4_000_000
SIDE = 128
PATCH = 8
FINE_PATCH = 4
FORMATS = {"PNG", "JPEG"}
PROTOCOL = "rgb-bilinear-128/mean-std-8x8/spatial-z/top-4/v1"
PROTOCOL_V2 = "roi-photometric-multiscale-grad/v2"
SUPPORTED_PROTOCOLS = {PROTOCOL, PROTOCOL_V2}
RISK_MULTIPLIERS = {
    "high_recall": 0.90,
    "balanced": 1.00,
    "low_fpr": 1.15,
}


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


def normalize_zones(zones: list[dict] | None) -> list[dict]:
    """Validate and normalize ROI/exclusion zones into [0.0, 1.0] coordinates."""
    if not zones:
        return []
    if not isinstance(zones, list) or len(zones) > 32:
        raise ValueError("Zones must be a list of at most 32 items")
    normalized: list[dict] = []
    for idx, raw in enumerate(zones):
        if not isinstance(raw, dict):
            raise ValueError("Each zone must be an object")
        kind = str(raw.get("kind", "include")).strip().lower()
        if kind not in {"include", "exclude"}:
            raise ValueError("Zone kind must be 'include' or 'exclude'")
        try:
            x = float(raw["x"])
            y = float(raw["y"])
            w = float(raw["w"])
            h = float(raw["h"])
            weight = float(raw.get("weight", 1.0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Zone geometry must contain finite numeric x, y, w, h") from exc
        if not all(math.isfinite(v) for v in (x, y, w, h, weight)):
            raise ValueError("Zone coordinates must be finite")
        if x < 0.0 or y < 0.0 or w <= 0.0 or h <= 0.0 or x + w > 1.0001 or y + h > 1.0001:
            raise ValueError("Zone coordinates must lie within [0.0, 1.0]")
        if not 0.1 <= weight <= 5.0:
            raise ValueError("Zone weight must be between 0.1 and 5.0")
        zone_id = str(raw.get("id") or f"zone-{idx + 1}").strip()[:40]
        name = str(raw.get("name") or f"Zone {idx + 1}").strip()[:64]
        normalized.append({
            "id": zone_id,
            "name": name,
            "kind": kind,
            "x": round(min(max(x, 0.0), 1.0), 6),
            "y": round(min(max(y, 0.0), 1.0), 6),
            "w": round(min(w, 1.0 - min(max(x, 0.0), 1.0)), 6),
            "h": round(min(h, 1.0 - min(max(y, 0.0), 1.0)), 6),
            "weight": round(weight, 3),
        })
    return normalized


@lru_cache(maxsize=64)
def _cached_zone_mask(grid_size: int, zones_key: tuple[tuple[str, float, float, float, float, float], ...]) -> np.ndarray:
    centers = (np.arange(grid_size, dtype=np.float32) + 0.5) / grid_size
    yy, xx = np.meshgrid(centers, centers, indexing="ij")

    includes = [z for z in zones_key if z[0] == "include"]
    excludes = [z for z in zones_key if z[0] == "exclude"]

    if includes:
        mask = np.zeros((grid_size, grid_size), dtype=np.float32)
        for _, x, y, w, h, weight in includes:
            inside = (xx >= x) & (xx <= x + w) & (yy >= y) & (yy <= y + h)
            mask = np.where(inside, np.maximum(mask, weight), mask)
    else:
        mask = np.ones((grid_size, grid_size), dtype=np.float32)

    for _, x, y, w, h, _ in excludes:
        inside = (xx >= x) & (xx <= x + w) & (yy >= y) & (yy <= y + h)
        mask = np.where(inside, np.float32(0.0), mask)

    if not np.any(mask > 0):
        raise ValueError("Active inspection mask excludes the entire frame")
    mask.setflags(write=False)
    return mask


def build_zone_mask(grid_size: int, zones: list[dict] | None) -> np.ndarray:
    """Build a resolution-invariant weight mask on a (grid_size, grid_size) grid."""
    valid = normalize_zones(zones)
    if not valid:
        return np.ones((grid_size, grid_size), dtype=np.float64)
    zones_key = tuple((z["kind"], z["x"], z["y"], z["w"], z["h"], z["weight"]) for z in valid)
    return _cached_zone_mask(grid_size, zones_key)


def capture_telemetry(rgb: np.ndarray, source_resolution: tuple[int, int] | None = None) -> dict:
    """Compute photometric telemetry for drift monitoring prior to normalization."""
    luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    info = {
        "mean_luma": round(float(luma.mean()), 5),
        "std_luma": round(float(luma.std()), 5),
        "min_luma": round(float(luma.min()), 5),
        "max_luma": round(float(luma.max()), 5),
    }
    if source_resolution is not None:
        info["source_resolution"] = [int(source_resolution[0]), int(source_resolution[1])]
    return info


def _sobel_magnitude(gray: np.ndarray) -> np.ndarray:
    g = np.asarray(gray, dtype=np.float32)
    padded = np.pad(g, 1, mode="edge")
    gx = (
        -padded[:-2, :-2] + padded[:-2, 2:]
        - 2.0 * padded[1:-1, :-2] + 2.0 * padded[1:-1, 2:]
        - padded[2:, :-2] + padded[2:, 2:]
    ) * np.float32(0.25)
    gy = (
        -padded[:-2, :-2] - 2.0 * padded[:-2, 1:-1] - padded[:-2, 2:]
        + padded[2:, :-2] + 2.0 * padded[2:, 1:-1] + padded[2:, 2:]
    ) * np.float32(0.25)
    return np.hypot(gx, gy)


def _photometric_normalize(rgb: np.ndarray, pixel_mask: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Normalize exposure/gain globally using active region mean/std while preserving local anomalies."""
    rgb32 = np.asarray(rgb, dtype=np.float32)
    luma = (
        np.float32(0.299) * rgb32[..., 0]
        + np.float32(0.587) * rgb32[..., 1]
        + np.float32(0.114) * rgb32[..., 2]
    )
    active = luma[pixel_mask] if pixel_mask is not None and np.any(pixel_mask) else luma.ravel()
    mean = np.float32(active.mean())
    scale = np.float32(max(float(active.std()), 0.08))
    inv_scale = np.float32(1.0) / scale
    norm_rgb = np.clip((rgb32 - mean) * inv_scale, np.float32(-4.0), np.float32(4.0))
    norm_luma = np.clip((luma - mean) * inv_scale, np.float32(-4.0), np.float32(4.0))
    grad = _sobel_magnitude(norm_luma)
    return norm_rgb, grad


def patch_features(rgb: np.ndarray, patch_size: int) -> np.ndarray:
    patches = rgb.reshape(SIDE // patch_size, patch_size, SIDE // patch_size, patch_size, 3)
    return np.concatenate((patches.mean(axis=(1, 3)), patches.std(axis=(1, 3))), axis=-1)


def _v2_patch_features_from_normalized(norm_rgb: np.ndarray, grad: np.ndarray, patch_size: int) -> np.ndarray:
    grid = SIDE // patch_size
    p_rgb = norm_rgb.reshape(grid, patch_size, grid, patch_size, 3)
    p_grad = grad.reshape(grid, patch_size, grid, patch_size)
    return np.concatenate(
        (
            p_rgb.mean(axis=(1, 3)),
            p_rgb.std(axis=(1, 3)),
            p_grad.mean(axis=(1, 3))[..., None],
            p_grad.max(axis=(1, 3))[..., None],
        ),
        axis=-1,
    )


def v2_patch_features(rgb: np.ndarray, patch_size: int, pixel_mask: np.ndarray | None = None) -> np.ndarray:
    """Photometrically normalized RGB + Sobel gradient descriptors per patch (8 channels)."""
    norm_rgb, grad = _photometric_normalize(rgb, pixel_mask=pixel_mask)
    return _v2_patch_features_from_normalized(norm_rgb, grad, patch_size)


def features(data: bytes) -> np.ndarray:
    return patch_features(image_array(data), PATCH)


def patch_score(
    descriptors: np.ndarray,
    center: np.ndarray,
    scale: np.ndarray,
    mask: np.ndarray | None = None,
    top_k: int = 4,
) -> float:
    residual = (descriptors - center) / scale
    patches = np.square(residual).mean(axis=-1)
    if mask is not None:
        active = (patches * mask)[mask > 0]
        if active.size == 0:
            raise ValueError("Active inspection mask excludes the entire frame")
    else:
        active = patches.ravel()
    k = min(top_k, active.size)
    return float(np.sqrt(np.partition(active, -k)[-k:].mean()))


def _patch_heatmap(
    descriptors: np.ndarray,
    center: np.ndarray,
    scale: np.ndarray,
    mask: np.ndarray | None = None,
) -> np.ndarray:
    residual = (descriptors - center) / scale
    grid = np.sqrt(np.square(residual).mean(axis=-1))
    if mask is not None:
        grid = np.where(mask > 0, grid * np.sqrt(mask), 0.0)
    return grid


def decision(score: float | None, threshold: float) -> str:
    if score is None or not math.isfinite(score):
        return "ERROR"
    return "FAIL" if score >= threshold else "PASS"


def effective_threshold(base_threshold: float, *, risk_profile: str = "balanced", override: float | None = None) -> float:
    if override is not None and math.isfinite(override) and override > 0:
        return float(override)
    mult = RISK_MULTIPLIERS.get(risk_profile, 1.0)
    return float(base_threshold * mult)


@dataclass(frozen=True)
class Detector:
    center: np.ndarray
    scale: np.ndarray
    threshold: float
    version: str
    protocol: str = PROTOCOL
    fine_center: np.ndarray | None = None
    fine_scale: np.ndarray | None = None
    coarse_norm: float = 1.0
    fine_norm: float = 1.0
    zones: tuple[dict, ...] = field(default_factory=tuple)
    photometric_baseline: dict = field(default_factory=dict)

    def _effective_zones(self, zones: list[dict] | None) -> list[dict]:
        return normalize_zones(zones) if zones is not None else list(self.zones)

    def score_array(
        self,
        rgb: np.ndarray,
        *,
        zones: list[dict] | None = None,
        return_heatmap: bool = False,
    ) -> float | tuple[float, list[list[float]]]:
        active_zones = self._effective_zones(zones)
        coarse_mask = build_zone_mask(SIDE // PATCH, active_zones) if active_zones else None

        if self.protocol == PROTOCOL:
            desc = patch_features(rgb, PATCH)
            val = patch_score(desc, self.center, self.scale, mask=coarse_mask)
            if not return_heatmap:
                return val
            hm = _patch_heatmap(desc, self.center, self.scale, mask=coarse_mask)
            norm = max(float(hm.max()), 1e-6)
            return val, np.round(hm / norm, 3).tolist()

        # PROTOCOL_V2: single-pass photometric normalization + multiscale (8x8 and 4x4) + Sobel gradient
        pixel_mask = (build_zone_mask(SIDE, active_zones) > 0) if active_zones else None
        fine_mask = build_zone_mask(SIDE // FINE_PATCH, active_zones) if active_zones else None

        norm_rgb, grad = _photometric_normalize(rgb, pixel_mask=pixel_mask)
        coarse_desc = _v2_patch_features_from_normalized(norm_rgb, grad, PATCH)
        fine_desc = _v2_patch_features_from_normalized(norm_rgb, grad, FINE_PATCH)

        c_raw = patch_score(coarse_desc, self.center, self.scale, mask=coarse_mask, top_k=4)
        f_raw = patch_score(fine_desc, self.fine_center, self.fine_scale, mask=fine_mask, top_k=4)
        val = float(max(c_raw / self.coarse_norm, f_raw / self.fine_norm))

        if not return_heatmap:
            return val
        c_hm = _patch_heatmap(coarse_desc, self.center, self.scale, mask=coarse_mask) / self.coarse_norm
        f_hm_32 = _patch_heatmap(fine_desc, self.fine_center, self.fine_scale, mask=fine_mask) / self.fine_norm
        f_hm_16 = f_hm_32.reshape(SIDE // PATCH, 2, SIDE // PATCH, 2).max(axis=(1, 3))
        hm = np.maximum(c_hm, f_hm_16)
        norm = max(float(hm.max()), 1e-6)
        return val, np.round(hm / norm, 3).tolist()

    def score(self, data: bytes, *, zones: list[dict] | None = None) -> float:
        return float(self.score_array(image_array(data), zones=zones, return_heatmap=False))

    def inspect_image(self, raw_img: Image.Image, *, zones: list[dict] | None = None) -> tuple[float, dict, list[list[float]]]:
        src_res = raw_img.size
        resized = raw_img.resize((SIDE, SIDE), Image.Resampling.BILINEAR)
        rgb = np.asarray(resized, dtype=np.float32) / np.float32(255.0)
        tel = capture_telemetry(rgb, source_resolution=src_res)
        active_zones = self._effective_zones(zones)
        tel["zone_count"] = len(active_zones)
        val, heatmap = self.score_array(rgb, zones=active_zones, return_heatmap=True)
        return float(val), tel, heatmap

    def inspect_bytes(self, data: bytes, *, zones: list[dict] | None = None) -> tuple[float, dict, list[list[float]]]:
        return self.inspect_image(decode(data, resize=False), zones=zones)

    @classmethod
    def load(cls, path: Path) -> Detector:
        return cls.from_bytes(path.read_bytes())

    @classmethod
    def from_bytes(cls, payload: bytes) -> Detector:
        model = json.loads(payload)
        proto = model.get("protocol")
        threshold = float(model["threshold"])
        if proto == PROTOCOL:
            center = np.asarray(model["center"], dtype=np.float64)
            scale = np.asarray(model["scale"], dtype=np.float64)
            shape = (SIDE // PATCH, SIDE // PATCH, 6)
            if (
                center.shape != shape or scale.shape != shape
                or not np.isfinite(center).all() or not np.isfinite(scale).all()
                or (scale <= 0).any() or not math.isfinite(threshold) or threshold <= 0
            ):
                raise ValueError("Invalid frozen model")
            return cls(center, scale, threshold, digest(payload), protocol=PROTOCOL)

        if proto == PROTOCOL_V2:
            center = np.asarray(model["center"], dtype=np.float64)
            scale = np.asarray(model["scale"], dtype=np.float64)
            fine_center = np.asarray(model["fine_center"], dtype=np.float64)
            fine_scale = np.asarray(model["fine_scale"], dtype=np.float64)
            coarse_norm = float(model.get("coarse_norm", 1.0))
            fine_norm = float(model.get("fine_norm", 1.0))
            c_shape = (SIDE // PATCH, SIDE // PATCH, 8)
            f_shape = (SIDE // FINE_PATCH, SIDE // FINE_PATCH, 8)
            if (
                center.shape != c_shape or scale.shape != c_shape
                or fine_center.shape != f_shape or fine_scale.shape != f_shape
                or not np.isfinite(center).all() or not np.isfinite(scale).all()
                or not np.isfinite(fine_center).all() or not np.isfinite(fine_scale).all()
                or (scale <= 0).any() or (fine_scale <= 0).any()
                or not math.isfinite(coarse_norm) or coarse_norm <= 0
                or not math.isfinite(fine_norm) or fine_norm <= 0
                or not math.isfinite(threshold) or threshold <= 0
            ):
                raise ValueError("Invalid frozen v2 model")
            zones = tuple(normalize_zones(model.get("zones") or []))
            baseline = model.get("photometric_baseline") or {}
            return cls(
                center=center,
                scale=scale,
                threshold=threshold,
                version=digest(payload),
                protocol=PROTOCOL_V2,
                fine_center=fine_center,
                fine_scale=fine_scale,
                coarse_norm=coarse_norm,
                fine_norm=fine_norm,
                zones=zones,
                photometric_baseline=baseline if isinstance(baseline, dict) else {},
            )

        raise ValueError("Invalid frozen model")


def fit(train: list[bytes], calibration: list[bytes], provenance: dict) -> dict:
    if len(train) < 2 or len(calibration) < 2:
        raise ValueError("Training and calibration each require two independent normals")
    bank = np.stack([features(data) for data in train])
    center = bank.mean(axis=0)
    scale = np.maximum(bank.std(axis=0), 0.035)
    detector = Detector(center, scale, 1.0, "", protocol=PROTOCOL)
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


def fit_v2(
    train: list[bytes],
    calibration: list[bytes],
    provenance: dict,
    *,
    zones: list[dict] | None = None,
) -> dict:
    """Fit photometric multiscale + gradient detector (v2) with optional ROI/exclusion zones."""
    if len(train) < 2 or len(calibration) < 2:
        raise ValueError("Training and calibration each require two independent normals")
    valid_zones = normalize_zones(zones)
    pixel_mask = (build_zone_mask(SIDE, valid_zones) > 0) if valid_zones else None
    coarse_mask = build_zone_mask(SIDE // PATCH, valid_zones) if valid_zones else None
    fine_mask = build_zone_mask(SIDE // FINE_PATCH, valid_zones) if valid_zones else None

    train_rgbs = [image_array(data) for data in train]
    cal_rgbs = [image_array(data) for data in calibration]

    coarse_bank = np.stack([v2_patch_features(rgb, PATCH, pixel_mask=pixel_mask) for rgb in train_rgbs])
    fine_bank = np.stack([v2_patch_features(rgb, FINE_PATCH, pixel_mask=pixel_mask) for rgb in train_rgbs])

    center = coarse_bank.mean(axis=0)
    scale = np.maximum(coarse_bank.std(axis=0), 0.10)
    fine_center = fine_bank.mean(axis=0)
    fine_scale = np.maximum(fine_bank.std(axis=0), 0.14)

    # Normalize each scale by its calibration max so neither scale dominates due to grid size.
    cal_coarse = [
        patch_score(v2_patch_features(rgb, PATCH, pixel_mask=pixel_mask), center, scale, mask=coarse_mask, top_k=4)
        for rgb in cal_rgbs
    ]
    cal_fine = [
        patch_score(v2_patch_features(rgb, FINE_PATCH, pixel_mask=pixel_mask), fine_center, fine_scale, mask=fine_mask, top_k=4)
        for rgb in cal_rgbs
    ]
    coarse_norm = max(float(max(cal_coarse)), 1e-6)
    fine_norm = max(float(max(cal_fine)), 1e-6)

    scores = [float(max(c / coarse_norm, f / fine_norm)) for c, f in zip(cal_coarse, cal_fine)]
    threshold = math.nextafter(max(scores), math.inf)

    tels = [capture_telemetry(rgb) for rgb in train_rgbs + cal_rgbs]
    lumas = [t["mean_luma"] for t in tels]
    contrasts = [t["std_luma"] for t in tels]
    photometric_baseline = {
        "luma_mean": round(float(np.mean(lumas)), 5),
        "luma_std": round(max(float(np.std(lumas)), 0.02), 5),
        "contrast_mean": round(float(np.mean(contrasts)), 5),
        "contrast_std": round(max(float(np.std(contrasts)), 0.015), 5),
        "score_p50": round(float(np.percentile(scores, 50)), 5),
        "score_p95": round(float(np.percentile(scores, 95)), 5),
    }

    return {
        "protocol": PROTOCOL_V2,
        "center": center.tolist(),
        "scale": scale.tolist(),
        "fine_center": fine_center.tolist(),
        "fine_scale": fine_scale.tolist(),
        "coarse_norm": coarse_norm,
        "fine_norm": fine_norm,
        "threshold": threshold,
        "zones": valid_zones,
        "calibration_scores": scores,
        "photometric_baseline": photometric_baseline,
        "provenance": provenance,
    }
