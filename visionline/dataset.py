import argparse
import hashlib
import io
import json
import platform
import random
import tarfile
import time
from itertools import groupby
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .vision import MAX_BYTES, Detector, InvalidImage, decision, digest, fit, image_bytes

SEED = 42
MVTEC_COUNTS = {"good": 20, "broken_large": 20, "broken_small": 22, "contamination": 21}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


def images(directory: Path) -> list[Path]:
    return sorted(path for path in directory.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES and path.is_file())


def make_demo(root: Path) -> None:
    rng = np.random.default_rng(SEED)
    for split, category, count in [("train", "good", 36), ("test", "good", 12), ("test", "defect", 12)]:
        folder = root / split / category
        folder.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            image = Image.new("RGB", (160, 160), (24, 31, 37))
            draw = ImageDraw.Draw(image)
            shift = int(rng.integers(-1, 2))
            draw.rounded_rectangle((48 + shift, 43, 112 + shift, 145), 12, fill=(147, 163, 172), outline=(210, 218, 224), width=2)
            draw.rounded_rectangle((67 + shift, 21, 93 + shift, 52), 3, fill=(103, 122, 133))
            draw.rectangle((61 + shift, 63, 66 + shift, 129), fill=(186, 198, 204))
            if category == "defect":
                x, y = rng.integers([55, 60], [80, 111])
                draw.ellipse((int(x), int(y), int(x + 19), int(y + 15)), fill=(49, 35, 30))
            pixels = np.asarray(image, dtype=np.int16) + rng.integers(-5, 6, (160, 160, 1))
            Image.fromarray(np.uint8(np.clip(pixels, 0, 255))).save(folder / f"{index:03}.png")

    replay = root / "replay"
    replay.mkdir(exist_ok=True)
    for index in range(12):
        for label, name in [("good", 2 * index), ("defect", 2 * index + 1)]:
            (replay / f"{name:03}.png").write_bytes((root / "test" / label / f"{index:03}.png").read_bytes())
    (replay / "024.png").write_bytes(b"corrupt image fixture")


def write_json(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(content, output, sort_keys=True, allow_nan=False)
        output.write("\n")


def freeze(root: Path, kind: str, output: Path, archive: Path | None = None) -> dict:
    paths = images(root / "train" / "good")
    if kind == "mvtec-bottle" and (len(paths) != 209 or archive is None):
        raise ValueError("Expected 209 bottle training normals and the source archive")
    random.Random(SEED).shuffle(paths)
    holdout = max(2, len(paths) // 5)
    calibration, training = paths[:holdout], paths[holdout:]
    provenance = {"dataset": kind, "seed": SEED, "test_protocol": "official-image-level-v1"}
    if archive:
        with archive.open("rb") as source:
            provenance["archive_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    samples = {}
    known = set()
    for name, group in (("train", training), ("calibration", calibration)):
        samples[name] = []
        provenance[name] = []
        for path in group:
            data = image_bytes(path)
            checksum = digest(data)
            if checksum in known:
                raise ValueError(f"Duplicate development image: {path.name}")
            known.add(checksum)
            samples[name].append(data)
            provenance[name].append({"path": path.relative_to(root).as_posix(), "sha256": checksum})
    artifact = fit(samples["train"], samples["calibration"], provenance)
    write_json(output, artifact)
    return {"train": len(training), "calibration": len(calibration), "threshold": artifact["threshold"],
            "calibration_score_min": min(artifact["calibration_scores"]),
            "model": Detector.load(output).version}


def average_precision(positives: list[dict], negatives: list[dict]) -> float | None:
    if not positives or not negatives:
        return None
    ranked = [(row["score"], True) for row in positives]
    ranked.extend((row["score"], False) for row in negatives)
    ranked.sort(key=lambda item: item[0], reverse=True)
    seen = detected = 0
    area = 0.0
    # One threshold accepts every image with the same score.
    for _, group in groupby(ranked, key=lambda item: item[0]):
        tied = list(group)
        new_positives = sum(is_anomaly for _, is_anomaly in tied)
        seen += len(tied)
        detected += new_positives
        area += (new_positives / len(positives)) * (detected / seen)
    return area


def rates(rows: list[dict]) -> dict:
    normal = [row for row in rows if row["label"] == "good"]
    defects = [row for row in rows if row["label"] != "good"]
    negatives = [row for row in normal if row["decision"] != "ERROR"]
    positives = [row for row in defects if row["decision"] != "ERROR"]
    tp = sum(row["decision"] == "FAIL" for row in positives)
    fp = sum(row["decision"] == "FAIL" for row in negatives)
    fn, tn = len(positives) - tp, len(negatives) - fp

    def ratio(numerator, denominator):
        return numerator / denominator if denominator else None

    wins = sum((p["score"] > n["score"]) + 0.5 * (p["score"] == n["score"]) for p in positives for n in negatives)
    return {
        "n": len(rows), "normal": len(normal), "anomaly": len(defects),
        "anomaly_prevalence": ratio(len(defects), len(rows)),
        "normal_errors": len(normal) - len(negatives), "anomaly_errors": len(defects) - len(positives),
        "scored_normal": len(negatives), "scored_anomaly": len(positives),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "auroc": ratio(wins, len(positives) * len(negatives)),
        "average_precision": average_precision(positives, negatives),
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "recall_all_anomalies": ratio(tp, len(defects)),
        "fpr": ratio(fp, fp + tn), "fnr": ratio(fn, fn + tp),
    }


def verify_archive(archive: Path, provenance: dict, checksums: dict) -> None:
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != provenance["archive_sha256"]:
            raise ValueError("Archive SHA-256 differs from the frozen model")
    missing = set(checksums)
    with tarfile.open(archive, "r|xz") as contents:
        for member in contents:
            name = member.name.removeprefix("./").removeprefix("bottle/")
            if name in checksums:
                if not member.isfile() or name not in missing:
                    raise ValueError(f"Unexpected archive member: {name}")
                with contents.extractfile(member) as image:
                    expected = hashlib.sha256()
                    while chunk := image.read(MAX_BYTES):
                        expected.update(chunk)
                if checksums[name] is not None and expected.hexdigest() != checksums[name]:
                    raise ValueError(f"Extracted image differs from the archive: {name}")
                missing.remove(name)
    if missing:
        raise ValueError(f"{len(missing)} manifest entries missing from the source archive")


def evaluate(root: Path, model: Path, output: Path, archive: Path | None = None) -> dict:
    payload = model.read_bytes()
    detector = Detector.from_bytes(payload)
    provenance = json.loads(payload)["provenance"]
    official = provenance["dataset"] == "mvtec-bottle"
    groups = {path.name: images(path) for path in sorted((root / "test").iterdir()) if path.is_dir()}
    if official:
        if archive is None:
            raise ValueError("Official evaluation requires the frozen source archive")
        if {key: len(paths) for key, paths in groups.items()} != MVTEC_COUNTS:
            raise ValueError("Unexpected official test groups or counts")
    checksums = {entry["path"]: entry["sha256"] for key in ("train", "calibration") for entry in provenance[key]}
    known = set(checksums.values())
    rows = []
    for label, paths in groups.items():
        for path in paths:
            checksum = None
            try:
                data = image_bytes(path)
                checksum = digest(data)
                if len(data) > MAX_BYTES:
                    with path.open("rb") as source:
                        checksum = hashlib.file_digest(source, "sha256").hexdigest()
                started = time.perf_counter_ns()
                score = detector.score(data)
                elapsed = (time.perf_counter_ns() - started) / 1e6
                with Image.open(io.BytesIO(data)) as image:
                    resolution = list(image.size)
            except (InvalidImage, OSError):
                score, elapsed, resolution = None, None, None
            result = decision(score, detector.threshold)
            if result != "ERROR":
                if checksum in known:
                    raise ValueError(f"Test duplicate or split overlap: {path}")
                known.add(checksum)
            relative_path = path.relative_to(root).as_posix()
            checksums[relative_path] = checksum
            rows.append({"path": relative_path, "sha256": checksum, "label": label,
                         "decision": result, "score": score if result != "ERROR" else None,
                         "inference_ms": elapsed, "resolution": resolution})
    if official:
        verify_archive(archive, provenance, checksums)
    metrics = rates(rows)
    report = {
        "dataset": provenance["dataset"], "model": detector.version, "threshold": detector.threshold,
        "metrics": metrics, "rows": rows, "environment": {"python": platform.python_version(), "numpy": np.__version__},
        "by_defect": {
            label: rates([row for row in rows if row["label"] in ("good", label)])
            for label in groups if label != "good"
        },
    }
    write_json(output, report)
    return metrics


def main():
    parser = argparse.ArgumentParser(description="Generate demo fixtures, freeze a model, or evaluate labeled test inputs.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("demo", "freeze", "evaluate"):
        command = commands.add_parser(name)
        command.add_argument("root", type=Path)
        if name != "demo":
            command.add_argument("model", type=Path)
        if name == "freeze":
            command.add_argument("--kind", choices=["synthetic", "mvtec-bottle"], required=True)
            command.add_argument("--archive", type=Path)
        if name == "evaluate":
            command.add_argument("report", type=Path)
            command.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.command == "demo":
        make_demo(args.root)
    elif args.command == "freeze":
        print(json.dumps(freeze(args.root, args.kind, args.model, args.archive)))
    else:
        print(json.dumps(evaluate(args.root, args.model, args.report, args.archive)))


if __name__ == "__main__":
    main()
