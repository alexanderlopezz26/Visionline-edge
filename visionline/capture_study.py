"""Freeze and evaluate the two contrast-study recipes on labeled local captures."""

import argparse
import csv
import hashlib
import json
import platform
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import __version__ as pillow_version

from .contrast_study import contrast_features, threshold_for
from .dataset import IMAGE_SUFFIXES, rates, write_json
from .vision import MAX_BYTES, PATCH, SIDE, Detector, InvalidImage, decision, digest, fit, image_array
from .vision import patch_features, patch_score

PROTOCOL = "independent-capture-contrast-v1"
FIELDS = ("image", "group", "split", "label")
DEVELOPMENT_SPLITS = {"train", "calibration", "development"}
THRESHOLD_POLICY = "floor(calibration images / 20); ties at cutoff excluded"


def read_capture(path: Path) -> tuple[bytes, str]:
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
        checksum = hashlib.sha256(data)
        if len(data) > MAX_BYTES:
            # Keep the decode limit while fingerprinting the entire readable file.
            while chunk := source.read(1024 * 1024):
                checksum.update(chunk)
    return data, checksum.hexdigest()


def provenance() -> dict:
    directory = Path(__file__).resolve().parent
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=directory, stderr=subprocess.DEVNULL,
            text=True, timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        revision = ""
    return {
        "repository_head": revision if re.fullmatch(r"[0-9a-f]{40,64}", revision) else None,
        "source_sha256": {name: digest((directory / name).read_bytes())
                          for name in ("capture_study.py", "contrast_study.py", "dataset.py", "vision.py")},
        "versions": {"python": platform.python_version(), "numpy": np.__version__, "pillow": pillow_version},
    }


@dataclass(frozen=True)
class Capture:
    image: Path
    group: str
    split: str
    label: str


def import_manifest(root: Path, manifest: Path, splits: set[str]) -> list[Capture]:
    root = root.resolve(strict=True)
    groups = {}
    images = set()
    captures = []
    with manifest.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(FIELDS):
            raise ValueError("Expected CSV header: image,group,split,label")
        for line, row in enumerate(reader, start=2):
            if None in row or any(not row[key] or not row[key].strip() for key in FIELDS):
                raise ValueError(f"Incomplete CSV row {line}")
            name, group, split, label = (row[key].strip() for key in FIELDS)
            relative = Path(name)
            image = (root / relative).resolve()
            if (relative.anchor or ".." in relative.parts or not image.is_relative_to(root)
                    or image.suffix.lower() not in IMAGE_SUFFIXES or image in images):
                raise ValueError(f"Invalid or duplicate relative image at CSV row {line}")
            if split not in splits or (split in {"train", "calibration"} and label != "good"):
                raise ValueError(f"Invalid split or label at CSV row {line}")
            if groups.setdefault(group, split) != split:
                raise ValueError(f"Capture group overlaps splits at CSV row {line}")
            images.add(image)
            captures.append(Capture(image, group, split, label))
    if not captures:
        raise ValueError("Manifest contains no captures")
    return captures


def scores(rgb, baseline: Detector, center, scale) -> tuple[float, float]:
    color = patch_score(patch_features(rgb, PATCH), baseline.center, baseline.scale)
    contrast = patch_score(contrast_features(rgb), center, scale)
    return color, contrast


def freeze(root: Path, csv_path: Path, output: Path) -> dict:
    captures = import_manifest(root, csv_path, DEVELOPMENT_SPLITS)
    inputs = {split: [] for split in ("train", "calibration")}
    fingerprints = set()
    for capture in captures:
        data, checksum = read_capture(capture.image)
        if checksum in fingerprints:
            raise ValueError("Duplicate image content in the development manifest")
        fingerprints.add(checksum)
        if capture.split in inputs:
            inputs[capture.split].append(data)
        else:
            image_array(data)
    train, calibration = inputs.values()
    model = fit(train, calibration, {})
    baseline = Detector.from_bytes(json.dumps(model).encode())
    bank = np.stack([contrast_features(image_array(data)) for data in train])
    center = bank.mean(axis=0)
    scale = np.maximum(bank.std(axis=0), 0.01)
    color, texture = zip(*(scores(image_array(data), baseline, center, scale) for data in calibration))
    normalizers = [max(max(values), 1e-12) for values in (color, texture)]
    combined = [max(a / normalizers[0], b / normalizers[1]) for a, b in zip(color, texture, strict=True)]
    budget = len(calibration) // 20
    artifact = {
        "protocol": PROTOCOL, "provenance": provenance(), "threshold_policy": THRESHOLD_POLICY,
        "baseline": model, "center": center.tolist(), "scale": scale.tolist(),
        "normalizers": normalizers, "calibration_fp_budget": budget,
        "thresholds": [threshold_for(color, budget), threshold_for(combined, budget)],
        "counts": {split: sum(capture.split == split for capture in captures)
                   for split in sorted(DEVELOPMENT_SPLITS)},
        "groups": sorted({capture.group for capture in captures}), "sha256": sorted(fingerprints),
    }
    write_json(output, artifact)
    return {"protocol": PROTOCOL, "counts": artifact["counts"], "calibration_fp_budget": budget}


def evaluate(root: Path, csv_path: Path, frozen: Path, output: Path) -> dict:
    payload = frozen.read_bytes()
    artifact = json.loads(payload)
    if artifact["protocol"] != PROTOCOL:
        raise ValueError("Unexpected frozen capture-study protocol")
    baseline = Detector.from_bytes(json.dumps(artifact["baseline"]).encode())
    center, scale = (np.asarray(artifact[key], dtype=float) for key in ("center", "scale"))
    shape = (SIDE // PATCH, SIDE // PATCH, 1)
    normalizers = np.asarray(artifact["normalizers"], dtype=float)
    thresholds = np.asarray(artifact["thresholds"], dtype=float)
    if (center.shape != shape or scale.shape != shape or normalizers.shape != (2,) or thresholds.shape != (2,)
            or not all(np.isfinite(value).all() for value in (center, scale, normalizers, thresholds))
            or (scale <= 0).any() or (normalizers <= 0).any() or (thresholds <= 0).any()):
        raise ValueError("Invalid frozen contrast parameters")

    captures = import_manifest(root, csv_path, {"final"})
    labels = {capture.label for capture in captures}
    if "good" not in labels or len(labels) < 2:
        raise ValueError("Final manifest requires both normals and defects")
    if set(artifact["groups"]).intersection(capture.group for capture in captures):
        raise ValueError("Final capture group overlaps development")

    fingerprints = set(artifact["sha256"])
    rows = ([], [])
    for capture in captures:
        try:
            data, checksum = read_capture(capture.image)
        except OSError:
            values = (None, None)
        else:
            if checksum in fingerprints:
                raise ValueError("Duplicate image content in final evaluation")
            fingerprints.add(checksum)
            try:
                rgb = image_array(data)
            except InvalidImage:
                values = (None, None)
            else:
                color, texture = scores(rgb, baseline, center, scale)
                values = (color, max(color / normalizers[0], texture / normalizers[1]))
        for model_rows, value, threshold in zip(rows, values, thresholds, strict=True):
            model_rows.append({"label": capture.label, "score": value, "decision": decision(value, threshold)})

    defects = sorted(labels - {"good"})
    report = {
        "protocol": PROTOCOL, "artifact_sha256": digest(payload),
        "freeze_provenance": artifact.get("provenance"), "evaluation_provenance": provenance(),
        "threshold_policy": THRESHOLD_POLICY,
        "calibration_fp_budget": artifact["calibration_fp_budget"], "development_counts": artifact["counts"],
        "final_groups": len({capture.group for capture in captures}),
    }
    for name, model_rows, threshold in zip(("baseline", "candidate"), rows, thresholds, strict=True):
        report[name] = {"threshold": float(threshold), "metrics": rates(model_rows),
                        "by_defect": {label: rates([row for row in model_rows if row["label"] in ("good", label)])
                                      for label in defects}}
    paired = {label: {"pass_to_fail": 0, "fail_to_pass": 0} for label in sorted(labels)}
    for before, after in zip(*rows, strict=True):
        changes = paired[before["label"]]
        transition = before["decision"], after["decision"]
        changes["pass_to_fail"] += transition == ("PASS", "FAIL")
        changes["fail_to_pass"] += transition == ("FAIL", "PASS")
    report["paired"] = paired
    write_json(output, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("freeze", "evaluate"):
        command = subparsers.add_parser(name)
        command.add_argument("root", type=Path)
        command.add_argument("manifest", type=Path)
        if name == "evaluate":
            command.add_argument("artifact", type=Path)
        command.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output path")
    try:
        if args.command == "freeze":
            result = freeze(args.root, args.manifest, args.output)
        else:
            result = evaluate(args.root, args.manifest, args.artifact, args.output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Capture study failed: {exc}\n")
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
