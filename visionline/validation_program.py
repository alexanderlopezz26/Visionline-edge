"""Industrial multi-condition validation program, leakage guards, and full industrial metrics.

Keeps MVTec AD explicitly isolated as an academic non-commercial benchmark (CC BY-NC-SA 4.0)
while enabling reproducible multi-product, multi-condition validation on authorized datasets
and commercially usable synthetic industrial fixtures.
"""
from __future__ import annotations

import json
import math
import platform
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .dataset import IMAGE_SUFFIXES, SEED, average_precision, rates
from .vision import (
    PROTOCOL,
    PROTOCOL_V2,
    Detector,
    InvalidImage,
    decision,
    decode,
    digest,
    effective_threshold,
    fit,
    fit_v2,
    image_bytes,
)

REQUIRED_SPLITS = ("train", "calibration", "validation", "test")

# Explicit dataset license registry so commercial vs academic boundaries stay verifiable in code.
DATASET_LICENSE_POLICY = {
    "mvtec-ad": {
        "license": "CC BY-NC-SA 4.0",
        "commercial_allowed": False,
        "role": "academic_benchmark_only",
        "notice": "Non-commercial academic benchmark only; never use to produce commercial distributions.",
    },
    "visa": {
        "license": "CC BY-NC-SA 4.0",
        "commercial_allowed": False,
        "role": "academic_benchmark_only",
        "notice": "Non-commercial academic benchmark only.",
    },
    "btad": {
        "license": "CC BY-SA 4.0",
        "commercial_allowed": True,
        "role": "commercial_with_sharealike",
        "notice": "Attribution and ShareAlike required.",
    },
    "neu-det": {
        "license": "CC BY 4.0",
        "commercial_allowed": True,
        "role": "commercial_with_attribution",
        "notice": "Verify curated mirror carries CC BY 4.0 before commercial redistribution.",
    },
    "visionline-industrial-suite": {
        "license": "MIT",
        "commercial_allowed": True,
        "role": "authorized_validation_suite",
        "notice": "Project-native reproducible multi-condition validation suite.",
    },
    "authorized-plant-captures": {
        "license": "Customer Authorized Proprietary",
        "commercial_allowed": True,
        "role": "authorized_site_validation",
        "notice": "Site-authorized captures with documented capture conditions.",
    },
}

RISK_THRESHOLDS_SPEC = {
    "high_recall": {
        "label": "Safety / Critical Defect (High Recall)",
        "multiplier": 0.90,
        "max_fnr_target": 0.05,
        "max_fpr_target": 0.15,
        "guidance": "Prioritize zero missed defects (low FNR) even at higher secondary review volume.",
    },
    "balanced": {
        "label": "Standard Production QA (Balanced)",
        "multiplier": 1.00,
        "max_fnr_target": 0.10,
        "max_fpr_target": 0.08,
        "guidance": "Balanced calibrated operating point for general visual QA.",
    },
    "low_fpr": {
        "label": "High-Throughput Cosmetic (Low False Reject)",
        "multiplier": 1.15,
        "max_fnr_target": 0.20,
        "max_fpr_target": 0.03,
        "guidance": "Minimize false rejects on high-speed lines where minor cosmetic variance is acceptable.",
    },
}


class LeakageError(ValueError):
    """Raised when exact or near-duplicate images cross dataset split boundaries."""


def perceptual_dhash(img: Image.Image) -> str:
    """Compute a deterministic 64-bit difference hash (16 hex chars) for an RGB/L image."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    arr = np.asarray(gray, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = 0
    for val in diff.ravel():
        bits = (bits << 1) | int(bool(val))
    return f"{bits:016x}"


def dhash_hamming(hash_a: str, hash_b: str) -> int:
    """Hamming distance between two 16-hex-character dHashes."""
    if not hash_a or not hash_b or len(hash_a) != 16 or len(hash_b) != 16:
        return 64
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()


def tiny_fingerprint(img: Image.Image) -> np.ndarray:
    """32x32 normalized float32 RGB thumbnail used to catch near-identical frames reliably."""
    thumb = img.convert("RGB").resize((32, 32), Image.Resampling.BILINEAR)
    return np.asarray(thumb, dtype=np.float32) / np.float32(255.0)


def check_split_leakage(
    split_records: dict[str, list[dict]],
    *,
    near_dup_mae: float = 0.0015,
) -> dict:
    """Verify strict separation across train/calibration/validation/test splits.

    Rejects both exact SHA-256 matches and pixel-space near-identical frames (MAE <= near_dup_mae)
    between any two splits.
    """
    seen_sha: dict[str, tuple[str, str]] = {}
    seen_thumbs: list[tuple[str, str, np.ndarray]] = []
    exact_duplicates = 0
    near_duplicates = 0

    for split_name in REQUIRED_SPLITS:
        for rec in split_records.get(split_name, []):
            sha = rec["sha256"]
            ref = f"{split_name}/{rec['filename']}"
            if sha in seen_sha:
                prev_split, prev_ref = seen_sha[sha]
                exact_duplicates += 1
                if prev_split != split_name:
                    raise LeakageError(
                        f"Exact SHA-256 leakage between '{prev_ref}' and '{ref}'"
                    )
            else:
                seen_sha[sha] = (split_name, ref)

            thumb = rec.get("thumb")
            if thumb is not None:
                for prev_split, prev_ref, prev_thumb in seen_thumbs:
                    if prev_split == split_name:
                        continue
                    mae = float(np.mean(np.abs(thumb - prev_thumb)))
                    if mae <= near_dup_mae:
                        near_duplicates += 1
                        raise LeakageError(
                            f"Near-duplicate frame leakage (MAE={mae:.5f}) between '{prev_ref}' and '{ref}'"
                        )
                seen_thumbs.append((split_name, ref, thumb))

    return {
        "leakage_detected": False,
        "exact_cross_split_matches": exact_duplicates,
        "near_cross_split_matches": near_duplicates,
        "near_dup_mae_threshold": near_dup_mae,
        "checked_splits": list(REQUIRED_SPLITS),
    }


def compute_industrial_metrics(
    rows: list[dict],
    *,
    total_wall_seconds: float | None = None,
    risk_profile: str = "balanced",
) -> dict:
    """Compute complete industrial QA metrics beyond AUROC.

    Includes: AUROC, Average Precision, Precision, Recall, F1, FPR, FNR,
    false_rejects (FP), false_accepts (FN), latency P50/P95, throughput (img/s),
    availability (%), per-condition breakdown, and risk-profile gate evaluation.
    """
    base = rates(rows)
    conf = base["confusion"]
    p = base["precision"] or 0.0
    r = base["recall"] or 0.0
    f1 = (2.0 * p * r / (p + r)) if (p + r) > 0 else 0.0

    timings = [float(row["inference_ms"]) for row in rows if row.get("inference_ms") is not None]
    lat_p50 = round(float(np.percentile(timings, 50)), 3) if timings else None
    lat_p95 = round(float(np.percentile(timings, 95)), 3) if timings else None

    if total_wall_seconds and total_wall_seconds > 0 and rows:
        throughput = round(len(rows) / total_wall_seconds, 2)
    elif timings and sum(timings) > 0:
        throughput = round(len(timings) / (sum(timings) / 1000.0), 2)
    else:
        throughput = None

    total_n = len(rows)
    errors = int(base["normal_errors"]) + int(base["anomaly_errors"])
    availability = round((total_n - errors) / total_n, 4) if total_n else None

    # Breakdown by capture condition (if present on rows)
    by_condition: dict[str, dict] = {}
    conditions = sorted({row.get("condition", "nominal") for row in rows})
    for cond in conditions:
        cond_rows = [row for row in rows if row.get("condition", "nominal") == cond]
        cr = rates(cond_rows)
        cp = cr["precision"] or 0.0
        crec = cr["recall"] or 0.0
        cf1 = (2.0 * cp * crec / (cp + crec)) if (cp + crec) > 0 else 0.0
        cond_timings = [float(x["inference_ms"]) for x in cond_rows if x.get("inference_ms") is not None]
        by_condition[cond] = {
            "n": cr["n"],
            "normal": cr["normal"],
            "anomaly": cr["anomaly"],
            "auroc": round(cr["auroc"], 4) if cr["auroc"] is not None else None,
            "precision": round(cr["precision"], 4) if cr["precision"] is not None else None,
            "recall": round(cr["recall"], 4) if cr["recall"] is not None else None,
            "f1": round(cf1, 4),
            "fpr": round(cr["fpr"], 4) if cr["fpr"] is not None else None,
            "fnr": round(cr["fnr"], 4) if cr["fnr"] is not None else None,
            "false_rejects": cr["confusion"]["fp"],
            "false_accepts": cr["confusion"]["fn"],
            "latency_p50_ms": round(float(np.percentile(cond_timings, 50)), 3) if cond_timings else None,
            "latency_p95_ms": round(float(np.percentile(cond_timings, 95)), 3) if cond_timings else None,
        }

    # Breakdown by camera profile (if present on rows)
    by_camera: dict[str, dict] = {}
    cameras = sorted({row.get("camera", "default_camera") for row in rows})
    for cam in cameras:
        cam_rows = [row for row in rows if row.get("camera", "default_camera") == cam]
        cmr = rates(cam_rows)
        cmp_p = cmr["precision"] or 0.0
        cmp_r = cmr["recall"] or 0.0
        cmp_f1 = (2.0 * cmp_p * cmp_r / (cmp_p + cmp_r)) if (cmp_p + cmp_r) > 0 else 0.0
        by_camera[cam] = {
            "n": cmr["n"],
            "auroc": round(cmr["auroc"], 4) if cmr["auroc"] is not None else None,
            "f1": round(cmp_f1, 4),
            "fpr": round(cmr["fpr"], 4) if cmr["fpr"] is not None else None,
            "fnr": round(cmr["fnr"], 4) if cmr["fnr"] is not None else None,
            "false_rejects": cmr["confusion"]["fp"],
            "false_accepts": cmr["confusion"]["fn"],
        }

    # Breakdown by defect category
    defect_labels = sorted({row["label"] for row in rows if row.get("label") and row["label"] != "good"})
    by_defect: dict[str, dict] = {}
    for dlabel in defect_labels:
        sub = [row for row in rows if row["label"] in ("good", dlabel)]
        dr = rates(sub)
        by_defect[dlabel] = {
            "count": dr["anomaly"],
            "recall": round(dr["recall"], 4) if dr["recall"] is not None else None,
            "fnr": round(dr["fnr"], 4) if dr["fnr"] is not None else None,
            "false_accepts": dr["confusion"]["fn"],
            "auroc": round(dr["auroc"], 4) if dr["auroc"] is not None else None,
        }

    # Risk-policy threshold compliance check (ensures AUROC isn't optimized while FNR explodes)
    policy = RISK_THRESHOLDS_SPEC.get(risk_profile, RISK_THRESHOLDS_SPEC["balanced"])
    fnr_val = base["fnr"] if base["fnr"] is not None else 0.0
    fpr_val = base["fpr"] if base["fpr"] is not None else 0.0
    risk_warnings: list[str] = []
    if fnr_val > policy["max_fnr_target"]:
        risk_warnings.append(
            f"FNR {fnr_val:.3f} exceeds risk-profile target {policy['max_fnr_target']:.3f} "
            f"({conf['fn']} missed defects / false accepts)."
        )
    if fpr_val > policy["max_fpr_target"]:
        risk_warnings.append(
            f"FPR {fpr_val:.3f} exceeds risk-profile target {policy['max_fpr_target']:.3f} "
            f"({conf['fp']} false rejects)."
        )

    positives = [r_row for r_row in rows if r_row["label"] != "good" and r_row["decision"] != "ERROR"]
    negatives = [r_row for r_row in rows if r_row["label"] == "good" and r_row["decision"] != "ERROR"]
    ap = average_precision(positives, negatives)

    return {
        "n": total_n,
        "normal": base["normal"],
        "anomaly": base["anomaly"],
        "errors": errors,
        "normal_errors": base["normal_errors"],
        "anomaly_errors": base["anomaly_errors"],
        "auroc": round(base["auroc"], 4) if base["auroc"] is not None else None,
        "average_precision": round(ap, 4) if ap is not None else None,
        "precision": round(base["precision"], 4) if base["precision"] is not None else None,
        "recall": round(base["recall"], 4) if base["recall"] is not None else None,
        "f1": round(f1, 4),
        "fpr": round(base["fpr"], 4) if base["fpr"] is not None else None,
        "fnr": round(base["fnr"], 4) if base["fnr"] is not None else None,
        "false_rejects": conf["fp"],
        "false_accepts": conf["fn"],
        "confusion": conf,
        "latency_p50_ms": lat_p50,
        "latency_p95_ms": lat_p95,
        "throughput_fps": throughput,
        "availability": availability,
        "risk_profile": risk_profile,
        "risk_policy": policy,
        "risk_policy_met": len(risk_warnings) == 0,
        "risk_warnings": risk_warnings,
        "by_condition": by_condition,
        "by_camera": by_camera,
        "by_defect": by_defect,
    }


@dataclass(frozen=True)
class SurfaceProductSpec:
    sku: str
    product_type: str
    surface: str
    base_rgb: tuple[int, int, int]
    accent_rgb: tuple[int, int, int]
    bg_rgb: tuple[int, int, int]


INDUSTRIAL_PRODUCTS = (
    SurfaceProductSpec("ALU-HSG-100", "brushed_metal_housing", "brushed_aluminum", (166, 174, 182), (112, 122, 132), (24, 30, 36)),
    SurfaceProductSpec("CER-TILE-200", "matte_ceramic_substrate", "matte_ceramic", (212, 206, 196), (178, 170, 158), (32, 34, 38)),
    SurfaceProductSpec("CAP-POLY-300", "glossy_polymer_cap", "glossy_polymer", (56, 108, 154), (92, 148, 196), (20, 24, 28)),
)


def _render_product_sample(
    spec: SurfaceProductSpec,
    rng: np.random.Generator,
    *,
    label: str = "good",
    illumination: float = 1.0,
    exposure_ev: float = 0.0,
    focus_blur_px: float = 0.0,
    shift_xy: tuple[int, int] = (0, 0),
    camera_profile: str = "cam_a_160",
) -> tuple[Image.Image, dict]:
    """Render a deterministic industrial part under controlled capture conditions."""
    size = 192 if camera_profile == "cam_b_192_soft" else 160
    img = Image.new("RGB", (size, size), spec.bg_rgb)
    draw = ImageDraw.Draw(img)
    scale = size / 160.0
    dx, dy = shift_xy

    # Base part silhouette by product family
    if label == "unknown_product":
        # Out-of-distribution foreign SKU (octagonal dark copper gear-like piece)
        cx, cy = int(80 * scale) + dx, int(80 * scale) + dy
        rad = int(42 * scale)
        pts = [
            (cx + int(rad * math.cos(a)), cy + int(rad * math.sin(a)))
            for a in np.linspace(0, 2 * math.pi, 9)[:-1]
        ]
        draw.polygon(pts, fill=(168, 92, 48), outline=(228, 168, 108))
        draw.ellipse((cx - int(14 * scale), cy - int(14 * scale), cx + int(14 * scale), cy + int(14 * scale)), fill=(28, 22, 18))
    elif spec.product_type == "brushed_metal_housing":
        x0, y0 = int(34 * scale) + dx, int(36 * scale) + dy
        x1, y1 = int(126 * scale) + dx, int(132 * scale) + dy
        draw.rounded_rectangle((x0, y0, x1, y1), int(10 * scale), fill=spec.base_rgb, outline=(218, 224, 230), width=2)
        draw.ellipse((x0 + int(12 * scale), y0 + int(12 * scale), x0 + int(24 * scale), y0 + int(24 * scale)), fill=(58, 66, 74))
        draw.ellipse((x1 - int(24 * scale), y1 - int(24 * scale), x1 - int(12 * scale), y1 - int(12 * scale)), fill=(58, 66, 74))
        draw.rectangle((x0 + int(24 * scale), y0 + int(36 * scale), x1 - int(24 * scale), y1 - int(36 * scale)), fill=spec.accent_rgb)
    elif spec.product_type == "matte_ceramic_substrate":
        x0, y0 = int(30 * scale) + dx, int(30 * scale) + dy
        x1, y1 = int(130 * scale) + dx, int(130 * scale) + dy
        draw.rectangle((x0, y0, x1, y1), fill=spec.base_rgb, outline=(235, 230, 220), width=2)
        for gx in range(x0 + int(18 * scale), x1 - int(12 * scale), int(22 * scale)):
            draw.line((gx, y0 + int(14 * scale), gx, y1 - int(14 * scale)), fill=spec.accent_rgb, width=2)
    else:  # glossy_polymer_cap
        x0, y0 = int(34 * scale) + dx, int(34 * scale) + dy
        x1, y1 = int(126 * scale) + dx, int(126 * scale) + dy
        draw.ellipse((x0, y0, x1, y1), fill=spec.base_rgb, outline=(185, 215, 238), width=2)
        draw.ellipse((x0 + int(16 * scale), y0 + int(16 * scale), x1 - int(16 * scale), y1 - int(16 * scale)), fill=spec.accent_rgb)

    # Inject labeled defects
    if label == "subtle_scratch":
        sx = int((52 + int(rng.integers(0, 26))) * scale) + dx
        sy = int((52 + int(rng.integers(0, 26))) * scale) + dy
        draw.line((sx, sy, sx + int(36 * scale), sy + int(18 * scale)), fill=(48, 42, 40), width=max(2, int(2 * scale)))
    elif label == "surface_stain":
        sx = int((56 + int(rng.integers(0, 24))) * scale) + dx
        sy = int((56 + int(rng.integers(0, 24))) * scale) + dy
        draw.ellipse((sx, sy, sx + int(22 * scale), sy + int(17 * scale)), fill=(72, 54, 42))
    elif label == "edge_chip":
        cx = int(116 * scale) + dx
        cy = int(48 * scale) + dy
        draw.polygon([(cx, cy), (cx + int(16 * scale), cy + int(8 * scale)), (cx + int(4 * scale), cy + int(22 * scale))], fill=spec.bg_rgb)

    # Surface texture + camera sensor noise + subtle per-part specular/illumination gradient
    arr = np.asarray(img, dtype=np.float32)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / float(size)
    grad_x = float(rng.uniform(-4.5, 4.5))
    grad_y = float(rng.uniform(-4.5, 4.5))
    arr = arr + (xx[..., None] - 0.5) * grad_x + (yy[..., None] - 0.5) * grad_y
    if spec.surface == "brushed_aluminum":
        streaks = rng.normal(0.0, 3.2, (size, 1, 1))
        arr = arr + streaks
    noise_sigma = 4.2 if camera_profile == "cam_b_192_soft" else 2.8
    arr = arr + rng.normal(0.0, noise_sigma, arr.shape)
    img = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))

    effective_gain = illumination * (2.0 ** exposure_ev)
    if effective_gain != 1.0:
        img = ImageEnhance.Brightness(img).enhance(effective_gain)
    blur_radius = focus_blur_px + (0.6 if camera_profile == "cam_b_192_soft" else 0.0)
    if blur_radius > 0.0:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    conditions = {
        "sku": spec.sku,
        "product_type": spec.product_type,
        "surface": spec.surface,
        "illumination_gain": illumination,
        "exposure_ev": exposure_ev,
        "focus_blur_px": round(blur_radius, 2),
        "position_shift_px": list(shift_xy),
        "camera_profile": camera_profile,
        "resolution": [size, size],
    }
    return img, conditions


def generate_industrial_validation_suite(
    output_dir: Path,
    *,
    products: tuple[SurfaceProductSpec, ...] = INDUSTRIAL_PRODUCTS,
    seed: int = SEED,
) -> dict:
    """Create a commercially licensed, multi-product, multi-condition validation dataset.

    Generates strict train / calibration / validation / test splits with capture condition
    metadata per image and zero leakage across splits.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    suite_manifest = {
        "suite_id": "visionline-industrial-suite",
        "license": "MIT",
        "commercial_allowed": True,
        "seed": seed,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "products": {},
    }

    for p_idx, spec in enumerate(products):
        sku_dir = output_dir / spec.sku
        records: list[dict] = []

        def _save(
            split: str,
            label: str,
            cond_name: str,
            idx: int,
            *,
            illum=1.0,
            exposure_ev=0.0,
            focus_blur=0.0,
            shift=(0, 0),
            cam="cam_a_160",
        ):
            folder = sku_dir / split / label
            folder.mkdir(parents=True, exist_ok=True)
            img, cond = _render_product_sample(
                spec,
                rng,
                label=label,
                illumination=illum,
                exposure_ev=exposure_ev,
                focus_blur_px=focus_blur,
                shift_xy=shift,
                camera_profile=cam,
            )
            fname = f"{cond_name}_{idx:03d}.png"
            out_path = folder / fname
            img.save(out_path, format="PNG")
            raw = out_path.read_bytes()
            records.append({
                "path": out_path.relative_to(sku_dir).as_posix(),
                "split": split,
                "label": label,
                "condition": cond_name,
                "sha256": digest(raw),
                "dhash": perceptual_dhash(img),
                "capture_conditions": cond,
            })

        # Train (20 normals across slight real-world tolerance)
        for i in range(20):
            _save("train", "good", "nominal", i, illum=float(1.0 + rng.uniform(-0.04, 0.04)), shift=(int(rng.integers(-1, 2)), int(rng.integers(-1, 2))))
        # Calibration (8 independent normals)
        for i in range(8):
            _save("calibration", "good", "nominal", i, illum=float(1.0 + rng.uniform(-0.05, 0.05)), shift=(int(rng.integers(-1, 2)), int(rng.integers(-1, 2))))
        # Validation (independent clean + defect split for model selection & gating)
        for i in range(6):
            _save("validation", "good", "nominal", i, illum=1.0)
        for i in range(4):
            _save("validation", "subtle_scratch", "subtle_defect", i)
            _save("validation", "surface_stain", "surface_defect", i)

        # Test split: diverse industrial stress conditions
        for i in range(5):
            _save("test", "good", "nominal", i, illum=1.0, cam="cam_a_160")
        for i in range(4):
            _save("test", "good", "lighting_shift", i, illum=0.76 if i % 2 == 0 else 1.24, cam="cam_a_160")
        for i in range(4):
            _save("test", "good", "position_shift", i, shift=(2 if i % 2 == 0 else -2, 1 if i < 2 else -1), cam="cam_a_160")
        for i in range(4):
            _save("test", "good", "alternate_camera", i, illum=1.04, cam="cam_b_192_soft")
        for i in range(3):
            _save("test", "good", "focus_blur", i, focus_blur=0.85, cam="cam_a_160")
        for i in range(3):
            _save("test", "good", "exposure_shift", i, exposure_ev=-0.35 if i % 2 == 0 else 0.30, cam="cam_a_160")

        for i in range(4):
            _save("test", "subtle_scratch", "subtle_defect", i, illum=0.92 if i % 2 else 1.08)
        for i in range(4):
            _save("test", "surface_stain", "lighting_shift", i, illum=0.80 if i % 2 else 1.20)
        for i in range(3):
            _save("test", "edge_chip", "alternate_camera", i, cam="cam_b_192_soft")
        for i in range(2):
            _save("test", "subtle_scratch", "focus_blur", i, focus_blur=0.85, cam="cam_a_160")
        for i in range(2):
            _save("test", "surface_stain", "exposure_shift", i, exposure_ev=-0.30 if i % 2 == 0 else 0.28)
        for i in range(3):
            _save("test", "unknown_product", "unknown_product", i, illum=1.0)

        manifest_path = sku_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "sku": spec.sku,
                    "product_type": spec.product_type,
                    "surface": spec.surface,
                    "license": "MIT",
                    "commercial_allowed": True,
                    "seed": seed + p_idx,
                    "records": records,
                },
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
        suite_manifest["products"][spec.sku] = {
            "product_type": spec.product_type,
            "surface": spec.surface,
            "total_images": len(records),
        }

    (output_dir / "suite_manifest.json").write_text(
        json.dumps(suite_manifest, indent=2) + "\n", encoding="utf-8"
    )
    return suite_manifest


def _load_split_records(sku_dir: Path) -> dict[str, list[dict]]:
    manifest_file = sku_dir / "manifest.json"
    condition_by_path: dict[str, str] = {}
    camera_by_path: dict[str, str] = {}
    if manifest_file.is_file():
        mdata = json.loads(manifest_file.read_text(encoding="utf-8"))
        for entry in mdata.get("records", []):
            condition_by_path[entry["path"]] = entry.get("condition", "nominal")
            cc = entry.get("capture_conditions") or {}
            camera_by_path[entry["path"]] = str(cc.get("camera_profile") or "cam_a_160")

    split_records: dict[str, list[dict]] = {s: [] for s in REQUIRED_SPLITS}
    for split_name in REQUIRED_SPLITS:
        split_dir = sku_dir / split_name
        if not split_dir.is_dir():
            continue
        for label_dir in sorted(p for p in split_dir.iterdir() if p.is_dir()):
            for img_path in sorted(p for p in label_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES):
                raw = image_bytes(img_path)
                rel = img_path.relative_to(sku_dir).as_posix()
                try:
                    pil_img = decode(raw, resize=False)
                    thumb = tiny_fingerprint(pil_img)
                    dh = perceptual_dhash(pil_img)
                except InvalidImage:
                    thumb = None
                    dh = ""
                split_records[split_name].append({
                    "path": img_path,
                    "rel_path": rel,
                    "filename": img_path.name,
                    "label": label_dir.name,
                    "condition": condition_by_path.get(rel, "nominal"),
                    "camera": camera_by_path.get(rel, "cam_a_160"),
                    "bytes": raw,
                    "sha256": digest(raw),
                    "dhash": dh,
                    "thumb": thumb,
                })
    return split_records


def run_sku_validation(
    sku_dir: Path,
    *,
    protocols: tuple[str, ...] = (PROTOCOL, PROTOCOL_V2),
    risk_profile: str = "balanced",
    zones: list[dict] | None = None,
    station_name: str = "Station 01 (Offline Validation)",
    recipe_name: str | None = None,
) -> dict:
    """Train, calibrate, validate, and compare protocols on a single SKU with strict leakage checks."""
    sku_dir = Path(sku_dir)
    split_records = _load_split_records(sku_dir)
    for split_name in REQUIRED_SPLITS:
        if not split_records[split_name]:
            raise ValueError(f"SKU directory '{sku_dir.name}' is missing required split '{split_name}'")

    leakage_report = check_split_leakage(split_records)
    train_bytes = [r["bytes"] for r in split_records["train"] if r["label"] == "good"]
    cal_bytes = [r["bytes"] for r in split_records["calibration"] if r["label"] == "good"]
    if len(train_bytes) < 2 or len(cal_bytes) < 2:
        raise ValueError("Train and calibration splits each require at least 2 'good' images")

    comparisons: dict[str, dict] = {}
    for proto in protocols:
        prov = {
            "sku": sku_dir.name,
            "train_count": len(train_bytes),
            "calibration_count": len(cal_bytes),
            "protocol": proto,
        }
        artifact = fit_v2(train_bytes, cal_bytes, prov, zones=zones) if proto == PROTOCOL_V2 else fit(train_bytes, cal_bytes, prov)
        payload = json.dumps(artifact, sort_keys=True, allow_nan=False).encode("utf-8")
        detector = Detector.from_bytes(payload)
        thresh = effective_threshold(detector.threshold, risk_profile=risk_profile)

        eval_results: dict[str, dict] = {}
        for eval_split in ("validation", "test"):
            rows: list[dict] = []
            wall_start = time.perf_counter()
            for rec in split_records[eval_split]:
                t0 = time.perf_counter_ns()
                try:
                    score = detector.score(rec["bytes"], zones=zones)
                    elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
                except (InvalidImage, ValueError):
                    score, elapsed_ms = None, None
                rows.append({
                    "label": rec["label"],
                    "condition": rec["condition"],
                    "camera": rec.get("camera", "cam_a_160"),
                    "score": score,
                    "decision": decision(score, thresh),
                    "inference_ms": elapsed_ms,
                })
            wall_s = time.perf_counter() - wall_start
            eval_results[eval_split] = compute_industrial_metrics(
                rows, total_wall_seconds=wall_s, risk_profile=risk_profile
            )

        comparisons[proto] = {
            "model_sha256": detector.version,
            "base_threshold": detector.threshold,
            "effective_threshold": thresh,
            "validation": eval_results["validation"],
            "test": eval_results["test"],
        }

    delta_summary = {}
    if PROTOCOL in comparisons and PROTOCOL_V2 in comparisons:
        v1_t = comparisons[PROTOCOL]["test"]
        v2_t = comparisons[PROTOCOL_V2]["test"]
        delta_summary = {
            "auroc_delta_v2_minus_v1": round((v2_t["auroc"] or 0.0) - (v1_t["auroc"] or 0.0), 4),
            "f1_delta_v2_minus_v1": round((v2_t["f1"] or 0.0) - (v1_t["f1"] or 0.0), 4),
            "fpr_delta_v2_minus_v1": round((v2_t["fpr"] or 0.0) - (v1_t["fpr"] or 0.0), 4),
            "fnr_delta_v2_minus_v1": round((v2_t["fnr"] or 0.0) - (v1_t["fnr"] or 0.0), 4),
        }

    return {
        "sku": sku_dir.name,
        "station": station_name,
        "recipe": recipe_name or f"{sku_dir.name} Validation Recipe",
        "cameras": sorted({r.get("camera", "cam_a_160") for r in split_records["test"]}),
        "risk_profile": risk_profile,
        "split_counts": {k: len(v) for k, v in split_records.items()},
        "leakage_audit": leakage_report,
        "protocols": comparisons,
        "v2_vs_v1_test_delta": delta_summary,
    }


def run_validation_program(
    suite_dir: Path,
    *,
    output_report: Path | None = None,
    risk_profile: str = "balanced",
    generate_if_missing: bool = False,
) -> dict:
    """Execute the full multi-SKU industrial validation program and optionally persist JSON report."""
    suite_dir = Path(suite_dir)
    if generate_if_missing and not (suite_dir / "suite_manifest.json").is_file():
        generate_industrial_validation_suite(suite_dir)

    sku_dirs = sorted(
        p for p in suite_dir.iterdir()
        if p.is_dir() and (p / "train").is_dir()
    )
    if not sku_dirs:
        raise ValueError(f"No valid SKU directories found in '{suite_dir}'")

    sku_reports = [run_sku_validation(sku_dir, risk_profile=risk_profile) for sku_dir in sku_dirs]

    report = {
        "program": "VisionLine Industrial Validation Program v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "os": platform.platform(),
        },
        "academic_benchmark_separation": {
            "mvtec_ad_status": "academic_benchmark_only",
            "mvtec_ad_license": "CC BY-NC-SA 4.0 (Non-Commercial)",
            "industrial_commissioning_claimed": False,
        },
        "risk_profile": risk_profile,
        "sku_count": len(sku_reports),
        "skus": sku_reports,
    }
    if output_report is not None:
        output_report = Path(output_report)
        output_report.parent.mkdir(parents=True, exist_ok=True)
        output_report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report
