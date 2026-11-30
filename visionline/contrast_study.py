"""Compare RGB patches with a local-contrast feature on synthetic parts."""

import argparse
import io
import json
import math
import time
import tracemalloc
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .dataset import rates, write_json
from .vision import PATCH, SIDE, Detector, decision, digest, fit, image_array, patch_features, patch_score

SPLITS = {"train": (111, 40), "calibration": (222, 40), "development": (333, 12), "final": (444, 24)}
DEFECTS = ("small", "contamination", "low_contrast")
CALIBRATION_FP = 2


def captures(split: str) -> dict[str, list[bytes]]:
    seed, count = SPLITS[split]
    rng = np.random.default_rng(seed)
    groups = {"good": []}
    if split in ("development", "final"):
        groups.update((label, []) for label in DEFECTS)
    for _ in range(count):
        dx, dy = rng.integers(-2, 3, size=2)
        image = Image.new("RGB", (SIDE, SIDE), (35, 42, 48))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((32 + dx, 19 + dy, 96 + dx, 112 + dy), 12, fill=(145, 163, 173))
        draw.rectangle((43 + dx, 42 + dy, 50 + dx, 96 + dy), fill=(172, 188, 197))
        x, y = rng.integers([53, 38], [77, 86])
        light = rng.uniform(0.84, 1.14) + rng.uniform(-0.08, 0.08) * np.linspace(-1, 1, SIDE)
        base = np.asarray(image) * light[None, :, None] + rng.normal(0, 1.5, (SIDE, SIDE, 1))
        for label in groups:
            pixels = base.copy()
            if label == "small":
                pixels[y:y + 2, x:x + 2] -= 32
            elif label == "contamination":
                pixels[y:y + 5, x:x + 11] -= (10, 19, 24)
                pixels[y + 3:y + 8, x + 4:x + 9] -= (3, 8, 11)
            elif label == "low_contrast":
                pixels[y:y + 7, x:x + 7] -= 7
            buffer = io.BytesIO()
            Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).save(buffer, format="PNG")
            groups[label].append(buffer.getvalue())
    return groups


def contrast_features(rgb: np.ndarray) -> np.ndarray:
    luminance = rgb @ np.array([0.2126, 0.7152, 0.0722])
    gx = np.diff(luminance, axis=1, append=luminance[:, -1:])
    gy = np.diff(luminance, axis=0, append=luminance[-1:, :])
    padded = np.pad(luminance, 1, mode="edge")
    local_light = sum(padded[y:y + SIDE, x:x + SIDE] for x in range(3) for y in range(3)) / 9
    # El gradiente resalta bordes locales. El piso evita amplificar ruido en sombras.
    relative = np.hypot(gx, gy) / np.maximum(local_light, 0.1)
    tiles = relative.reshape(SIDE // PATCH, PATCH, SIDE // PATCH, PATCH)
    return np.percentile(tiles, 90, axis=(1, 3))[..., None]


def threshold_for(scores: list[float], false_positive_budget: int) -> float:
    # El empate en el límite se conserva completo por debajo del umbral.
    return math.nextafter(sorted(scores, reverse=True)[false_positive_budget], math.inf)


def evaluate_score(score, threshold, groups):
    rows = []
    for label, images in groups.items():
        for image in images:
            start = time.perf_counter_ns()
            value = score(image)
            rows.append({"label": label, "score": value, "decision": decision(value, threshold),
                         "ms": (time.perf_counter_ns() - start) / 1e6})

    tracemalloc.start()
    try:
        for images in groups.values():
            for image in images:
                score(image)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    p50, p95 = np.percentile([row["ms"] for row in rows], [50, 95])
    return rows, {"threshold": threshold, "metrics": rates(rows), "p50_ms": float(p50),
                  "p95_ms": float(p95), "peak_traced_scoring_bytes": peak,
                  "by_defect": {label: rates([row for row in rows if row["label"] in ("good", label)])
                                for label in DEFECTS}}


def run(split: str) -> dict:
    train, calibration = (captures(name)["good"] for name in ("train", "calibration"))
    groups = captures(split)
    all_images = train + calibration + [image for images in groups.values() for image in images]
    if len({digest(data) for data in all_images}) != len(all_images):
        raise ValueError("Duplicate capture across study inputs")
    baseline = Detector.from_bytes(json.dumps(fit(train, calibration, {})).encode())
    bank = np.stack([contrast_features(image_array(data)) for data in train])
    center, scale = bank.mean(axis=0), np.maximum(bank.std(axis=0), 0.01)

    def texture(rgb):
        return patch_score(contrast_features(rgb), center, scale)

    rgb_calibration = [baseline.score(image) for image in calibration]
    rgb_max = max(max(rgb_calibration), 1e-12)
    texture_max = max(max(texture(image_array(image)) for image in calibration), 1e-12)

    def combined(data):
        rgb = image_array(data)
        # La escala de calibración evita que una señal domine solo por sus unidades.
        color = patch_score(patch_features(rgb, PATCH), baseline.center, baseline.scale)
        return max(color / rgb_max, texture(rgb) / texture_max)

    original_rows, original = evaluate_score(
        baseline.score, threshold_for(rgb_calibration, CALIBRATION_FP), groups)
    candidate_rows, candidate = evaluate_score(
        combined, threshold_for([combined(data) for data in calibration], CALIBRATION_FP), groups)
    fp_budget = min(result["metrics"]["confusion"]["fp"] for result in (original, candidate))
    matched = {}
    for name, rows in (("baseline", original_rows), ("candidate", candidate_rows)):
        cutoff = threshold_for([row["score"] for row in rows if row["label"] == "good"], fp_budget)
        matched[name] = {label: sum(row["label"] == label and row["score"] >= cutoff for row in rows)
                         for label in groups}

    paired = {}
    for label in groups:
        pairs = [(before["decision"], after["decision"])
                 for before, after in zip(original_rows, candidate_rows, strict=True) if before["label"] == label]
        paired[label] = {"pass_to_fail": pairs.count(("PASS", "FAIL")),
                         "fail_to_pass": pairs.count(("FAIL", "PASS"))}
    return {"protocol": "local-contrast-v1", "split": split, "calibration_fp_budget": CALIBRATION_FP,
            "counts": {"train": len(train), "calibration": len(calibration),
                       **{label: len(images) for label, images in groups.items()}},
            "baseline": original, "candidate": candidate, "paired": paired,
            "matched_fp_budget": fp_budget, "matched_detections": matched}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--split", choices=("development", "final"), default="development")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Choose a new report path")
    write_json(args.report, run(args.split))


if __name__ == "__main__":
    main()
