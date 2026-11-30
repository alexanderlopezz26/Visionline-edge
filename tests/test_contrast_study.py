import numpy as np

from visionline.contrast_study import contrast_features, run, threshold_for


def test_budget_with_ties_and_flat_gradient():
    scores = [0.9, 0.8, 0.8, 0.1]
    cutoff = threshold_for(scores, 2)
    assert sum(score >= cutoff for score in scores) == 1
    assert np.all(contrast_features(np.full((128, 128, 3), 0.05)) == 0)


def test_development_study_counts_and_pairs():
    report = run("development")
    assert report["counts"] == dict(train=40, calibration=40, good=12, small=12,
                                    contamination=12, low_contrast=12)
    for method in ("baseline", "candidate"):
        result = report[method]
        assert result["metrics"]["scored_anomaly"] == 36
        assert result["metrics"]["scored_normal"] == 12
        assert 0 < result["p50_ms"] <= result["p95_ms"]
        assert report["matched_detections"][method]["good"] <= report["matched_fp_budget"]
    for label, changes in report["paired"].items():
        if label == "good":
            before, after = [report[key]["metrics"]["confusion"]["fp"] for key in ("baseline", "candidate")]
        else:
            before, after = [report[key]["by_defect"][label]["confusion"]["tp"]
                             for key in ("baseline", "candidate")]
        assert after - before == changes["pass_to_fail"] - changes["fail_to_pass"]
