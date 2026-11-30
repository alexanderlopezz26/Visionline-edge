import csv
import json
import subprocess
import sys

import pytest

from visionline.capture_study import evaluate, freeze
from visionline.contrast_study import captures


def write_manifest(path, rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(("image", "group", "split", "label"))
        writer.writerows(rows)


@pytest.fixture
def study(tmp_path):
    for split in ("train", "calibration", "development"):
        for index, image in enumerate(captures(split)["good"][:2]):
            (tmp_path / f"{split}-{index}.png").write_bytes(image)
    dev = tmp_path / "development.csv"
    write_manifest(dev, [(f"{split}-{index}.png", f"{split}-{index}", split, "good")
                         for split in ("train", "calibration", "development") for index in range(2)])
    final = tmp_path / "final.csv"
    test = captures("final")
    (tmp_path / "good.png").write_bytes(test["good"][0])
    (tmp_path / "small.png").write_bytes(test["small"][0])
    write_manifest(final, [("good.png", "final-a", "final", "good"),
                           ("small.png", "final-a", "final", "small"),
                           ("missing.png", "final-b", "final", "small")])
    return tmp_path, dev, final, tmp_path / "frozen.json"


def test_normal_cli_freezes_without_labels_and_reports_failed_inputs(study):
    root, dev, final, artifact = study
    output = root / "results.json"
    command = [sys.executable, "-m", "visionline.capture_study"]
    held_back = final.rename(root / "held-back.csv")
    subprocess.run([*command, "freeze", root, dev, artifact], check=True)
    frozen = artifact.read_bytes()
    held_back.rename(final)
    subprocess.run([*command, "evaluate", root, final, artifact, output], check=True)
    report = json.loads(output.read_bytes())
    assert artifact.read_bytes() == frozen
    assert report["final_groups"] == 2
    assert report["freeze_provenance"]["versions"]["python"]
    assert report["freeze_provenance"]["source_sha256"] == report["evaluation_provenance"]["source_sha256"]
    assert len(report["artifact_sha256"]) == 64
    for method in ("baseline", "candidate"):
        metrics = report[method]["metrics"]
        assert (metrics["n"], metrics["anomaly"], metrics["anomaly_errors"], metrics["scored_anomaly"]) == (3, 2, 1, 1)
        assert metrics["recall_all_anomalies"] == metrics["recall"] / 2
    assert "missing.png" not in output.read_text(encoding="utf-8")
    retry = subprocess.run([*command, "evaluate", root, final, artifact, output], capture_output=True)
    assert retry.returncode == 2


@pytest.mark.parametrize("case,message", [
    ("group", "group overlaps"),
    ("content", "Duplicate image content"),
    ("path", "Invalid or duplicate relative image"),
])
def test_evaluate_rejects_leakage_and_unsafe_paths(study, case, message):
    root, dev, final, artifact = study
    freeze(root, dev, artifact)
    image, group = "good.png", "final-a"
    if case == "group":
        group = "development-0"
    elif case == "content":
        (root / image).write_bytes((root / "train-0.png").read_bytes())
    else:
        image = "../outside.png"
    write_manifest(final, [(image, group, "final", "good"), ("small.png", "final-b", "final", "small")])
    output = root / "results.json"
    with pytest.raises(ValueError, match=message):
        evaluate(root, final, artifact, output)
    assert not output.exists()


def test_freeze_requires_normal_only_and_disjoint_groups(study):
    root, dev, _, artifact = study
    write_manifest(dev, [("train-0.png", "a", "train", "small")])
    with pytest.raises(ValueError, match="split or label"):
        freeze(root, dev, artifact)
    write_manifest(dev, [("train-0.png", "a", "train", "good"),
                         ("calibration-0.png", "a", "calibration", "good")])
    with pytest.raises(ValueError, match="group overlaps"):
        freeze(root, dev, artifact)
    assert not artifact.exists()


def test_duplicate_invalid_bytes_reject_final_manifest(study):
    root, dev, final, artifact = study
    freeze(root, dev, artifact)
    for name in ("small.png", "missing.png"):
        (root / name).write_bytes(b"same invalid capture")
    output = root / "results.json"
    with pytest.raises(ValueError, match="Duplicate image content"):
        evaluate(root, final, artifact, output)
    assert not output.exists()


def test_oversized_captures_use_full_digest_and_accept_legacy_artifact(study, monkeypatch):
    from visionline import capture_study

    root, dev, final, artifact = study
    freeze(root, dev, artifact)
    legacy = json.loads(artifact.read_bytes())
    for key in ("provenance", "threshold_policy"):
        del legacy[key]
    artifact.write_text(json.dumps(legacy), encoding="utf-8")
    monkeypatch.setattr(capture_study, "MAX_BYTES", 16)
    for name, suffix in (("small.png", b"x"), ("missing.png", b"y")):
        (root / name).write_bytes(b"a" * 17 + suffix)
    report = evaluate(root, final, artifact, root / "results.json")
    assert report["freeze_provenance"] is None
    assert report["candidate"]["metrics"]["anomaly_errors"] == 2
    (root / "missing.png").write_bytes((root / "small.png").read_bytes())
    with pytest.raises(ValueError, match="Duplicate image content"):
        evaluate(root, final, artifact, root / "duplicate.json")
