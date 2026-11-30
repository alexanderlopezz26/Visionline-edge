import io
import json
import math

import pytest
from PIL import Image

from visionline.dataset import evaluate, freeze, make_demo, rates
from visionline.experiment import DEFECTS, run
from visionline.vision import Detector, InvalidImage, decision, decode


@pytest.mark.parametrize("payload", [b"", b"broken PNG", b"x" * (8 * 1024 * 1024 + 1)])
def test_invalid_input(payload):
    with pytest.raises(InvalidImage):
        decode(payload)


@pytest.mark.parametrize("size,format", [((2048, 2048), "PNG"), ((32, 32), "GIF")])
def test_image_limits(size, format):
    content = io.BytesIO()
    Image.new("RGB", size).save(content, format=format)
    with pytest.raises(InvalidImage):
        decode(content.getvalue())


def test_calibration_is_disjoint_and_model_is_deterministic(tmp_path):
    root = tmp_path / "data"
    make_demo(root)
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    stats = freeze(root, "synthetic", first)
    assert stats == freeze(root, "synthetic", second)
    model = Detector.load(first)
    assert model.score((root / "test/good/001.png").read_bytes()) < model.threshold
    assert evaluate(root, first, tmp_path / "report.json")["auroc"] == 1.0


def test_decision_and_error_denominators():
    assert decision(1.0, 1.0) == "FAIL"
    assert decision(0.9, 1.0) == "PASS"
    assert decision(math.nan, 1.0) == "ERROR"
    rows = [
        {"label": "good", "decision": "PASS", "score": 0.1},
        {"label": "defect", "decision": "FAIL", "score": 1.5},
        {"label": "defect", "decision": "ERROR", "score": None},
    ]
    assert rates(rows)["anomaly_errors"] == 1
    assert rates(rows)["anomaly"] == 2


def test_evaluate_counts_identical_corrupt_inputs_as_errors(tmp_path):
    root = tmp_path / "data"
    make_demo(root)
    model = tmp_path / "model.json"
    freeze(root, "synthetic", model)
    for group in ("good", "defect"):
        (root / "test" / group / "invalid.png").write_bytes(b"invalid")
    metrics = evaluate(root, model, tmp_path / "report.json")
    assert metrics["scored_normal"] == metrics["scored_anomaly"] == 12
    assert metrics["normal_errors"] == metrics["anomaly_errors"] == 1
    assert metrics["recall"] == 1
    assert metrics["recall_all_anomalies"] == pytest.approx(12 / 13)
    report = json.loads((tmp_path / "report.json").read_bytes())
    assert report["by_defect"]["defect"]["recall_all_anomalies"] == pytest.approx(12 / 13)


def test_average_precision_groups_ties_and_excludes_errors():
    rows = [
        {"label": "defect", "decision": "FAIL", "score": 3.0},
        {"label": "good", "decision": "FAIL", "score": 3.0},
        {"label": "defect", "decision": "PASS", "score": 1.0},
        {"label": "defect", "decision": "ERROR", "score": None},
    ]
    expected = 0.5 * (1 / 2) + 0.5 * (2 / 3)
    assert rates(rows)["average_precision"] == pytest.approx(expected)
    assert rates(list(reversed(rows)))["average_precision"] == pytest.approx(expected)
    assert rates(rows[2:])["average_precision"] is None
    assert rates(rows[1:2])["average_precision"] is None
    assert rates(rows)["recall_all_anomalies"] == pytest.approx(1 / 3)


def test_synthetic_patch_experiment_evaluates_the_same_holdout():
    report = run()
    assert report["split"] == {"train": 29, "calibration": 7, "test": 36}
    for name in ("baseline", "multiscale"):
        result = report[name]
        assert result["metrics"]["scored_normal"] == 12
        assert result["metrics"]["scored_anomaly"] == 24
        assert result["by_defect"].keys() == DEFECTS.keys()
        assert all(group["scored_anomaly"] == 12 for group in result["by_defect"].values())
        assert result["inference_ms_p95"] > 0
        assert result["peak_traced_scoring_bytes"] > 0
