"""Compare two CPU scores on a generated, held-out synthetic stress set."""

import argparse
import io
import json
import math
import platform
import tempfile
import time
import tracemalloc
from pathlib import Path

import numpy as np
from PIL import Image

from .dataset import freeze, images, make_demo, rates, write_json
from .vision import (
    PATCH, Detector, InvalidImage, decision, decode, digest, image_array, image_bytes,
    patch_features, patch_score,
)

FINE_PATCH = 4
# Each defect is paired with the same unmodified test capture.
DEFECTS = {
    "small_low_contrast": (3, 3, -24),
    "diffuse_darkening": (12, 8, -14),
}


def stress_inputs(root: Path) -> dict[str, list[bytes]]:
    groups = {"good": [], **{label: [] for label in DEFECTS}}
    for index, path in enumerate(images(root / "test" / "good")):
        original = image_bytes(path)
        groups["good"].append(original)
        pixels = np.asarray(decode(original, resize=False), dtype=np.int16)
        x, y = 74 + (index * 7) % 17, 63 + (index * 11) % 36
        for label, (width, height, delta) in DEFECTS.items():
            modified = pixels.copy()
            region = modified[y:y + height, x:x + width]
            region[:] = np.clip(region + delta, 0, 255)
            buffer = io.BytesIO()
            Image.fromarray(modified.astype(np.uint8)).save(buffer, format="PNG")
            groups[label].append(buffer.getvalue())
    return groups


def measure(score, threshold, groups):
    rows = []
    for label, inputs in groups.items():
        for data in inputs:
            started = time.perf_counter_ns()
            try:
                value = score(data)
            except InvalidImage:
                value = None
            result = decision(value, threshold)
            rows.append({
                "label": label, "score": value, "decision": result,
                "inference_ms": (time.perf_counter_ns() - started) / 1e6,
            })

    # Trace the scoring pass separately so allocation tracking does not affect timing.
    tracemalloc.start()
    try:
        for inputs in groups.values():
            for data in inputs:
                try:
                    score(data)
                except InvalidImage:
                    continue
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {
        "threshold": threshold,
        "metrics": rates(rows),
        "by_defect": {
            label: rates([row for row in rows if row["label"] in ("good", label)])
            for label in DEFECTS
        },
        "inference_ms_p95": float(np.percentile([row["inference_ms"] for row in rows], 95)),
        "peak_traced_scoring_bytes": peak,
    }


def run() -> dict:
    with tempfile.TemporaryDirectory(prefix="visionline-experiment-") as directory:
        root = Path(directory)
        make_demo(root)
        artifact = root / "baseline.json"
        freeze(root, "synthetic", artifact)
        baseline = Detector.load(artifact)
        split = json.loads(artifact.read_bytes())["provenance"]
        train = [image_bytes(root / row["path"]) for row in split["train"]]
        calibration = [image_bytes(root / row["path"]) for row in split["calibration"]]
        groups = stress_inputs(root)

    development = {digest(data) for data in train + calibration}
    test = [digest(data) for inputs in groups.values() for data in inputs]
    if development.intersection(test) or len(set(test)) != len(test):
        raise ValueError("Synthetic stress set contains duplicate or overlapping images")
    bank = np.stack([patch_features(image_array(data), FINE_PATCH) for data in train])
    center, scale = bank.mean(axis=0), np.maximum(bank.std(axis=0), 0.035)

    def multiscale(data):
        rgb = image_array(data)
        coarse = patch_score(patch_features(rgb, PATCH), baseline.center, baseline.scale)
        fine = patch_score(patch_features(rgb, FINE_PATCH), center, scale)
        return max(coarse, fine)

    threshold = math.nextafter(max(map(multiscale, calibration)), math.inf)
    return {
        "protocol": "synthetic-paired-patches-v1",
        "environment": {"python": platform.python_version(), "numpy": np.__version__},
        "baseline_model": baseline.version,
        "split": {"train": len(train), "calibration": len(calibration), "test": len(test)},
        "baseline": measure(baseline.score, baseline.threshold, groups),
        "multiscale": measure(multiscale, threshold, groups),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="New JSON report path")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Choose a new report path")
    write_json(args.report, run())


if __name__ == "__main__":
    main()
