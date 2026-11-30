# Evaluation protocol

## Freeze record

MVTec AD bottle v1 was obtained from the [publisher's download page](https://www.mvtec.com/research-teaching/datasets/mvtec-ad/downloads). The archive was 155,880,244 bytes. Use it under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) and attribute Paul Bergmann, Michael Fauser, David Sattlegger and Carsten Steger for MVTec AD (CVPR 2019). The [publisher paper](https://www.mvtec.com/fileadmin/Redaktion/mvtec.com/05_research_teaching/datasets/mvtec_ad.pdf) describes the category and separates 209 training normals from 20 normal and 63 anomalous 900×900 test images.

| Frozen item | Value |
| --- | --- |
| Archive SHA-256 | `726512129cb3b1f47d4f6cd7c7fc9170db7fc209132249c788fec06029cb5dc3` |
| Model SHA-256 | `7b42b11e8270dc612e33773c19ba339eacc722654af63286dcb6b0fbc7086fe1` |
| Training | 168 normals |
| Calibration | 41 distinct normals |
| Split | Sort filenames, shuffle with Python seed 42, reserve the first 20% rounded down for calibration. |
| Score | RGB bilinear resize to 128², spatial 8×8 patches with six RGB mean and deviation features, scale floor 0.035, aggregate the four most deviant patches. |
| Threshold | First finite float above the largest calibration score. The range was 0.8274611590310925 to 2.7014031855145056. The frozen threshold is 2.701403185514506. |

Evaluate the intact official image-level test groups once with the frozen model. Report label and subtype counts, processing errors, scored denominators, AUROC (including half credit for ties), confusion matrix, precision, recall, FPR and FNR. Any test images that fail processing contribute to separate error denominators. Reserve subsequent model changes for a new validation protocol.

The target decision is whether a quality operator needs to review an item. False negatives miss anomalies and false positives send usable items to review. The maximum normal calibration rule passes the observed calibration normals by construction. Test FPR must be measured independently. Spatial features trade robustness to misalignment and lighting for less compute and additional sensitivity to local changes. A new candidate needs independent validation after the test is scored.

## Results

The first official run scored all 83 images, with 20 normals and 63 anomalies (75.9% prevalence). It recorded zero processing errors. Image AUROC was 0.9444.

| Metric | Result |
| --- | --- |
| True negatives | 19 of 20 |
| False positives | 1 of 20 |
| True positives | 47 of 63 |
| False negatives | 16 of 63 |
| Anomaly precision | 47 of 48, 97.9% |
| Anomaly recall | 47 of 63, 74.6% |
| False positive rate | 1 of 20, 5.0% |
| False negative rate | 16 of 63, 25.4% |

| Defect group | Detected | Missed | AUROC against the 20 normals |
| --- | ---: | ---: | ---: |
| Broken large | 17 of 20 | 3 | 0.9875 |
| Broken small | 17 of 22 | 5 | 0.9068 |
| Contamination | 13 of 21 | 8 | 0.9429 |

Contamination accounts for half of the missed anomalies. AUROC reflects ranking over thresholds. The measured recall describes performance at the frozen threshold. The small normal sample and elevated anomaly prevalence limit generalization of the rates and precision. The protocol measures image-level performance.

## Additional metrics for future evaluations

New reports include `average_precision` and `recall_all_anomalies` overall and by defect. Average precision is a non-interpolated summary of the precision–recall curve over scored inputs. Each distinct score adds the precision at that threshold weighted by the increase in recall. Tied scores enter together and the value is null if either scored class is absent. Compare it on the same inputs and report class prevalence. [Average precision definition](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html)

`recall` divides detected anomalies by scored anomalies. `recall_all_anomalies` divides detected anomalies by all labeled anomalies, including processing errors. A model that fails to process difficult inputs can otherwise look stronger when judged only on scored rows. The report retains the two error counts and both class denominators.

For a comparative experiment, separate independent inputs by part, batch or acquisition session before training, calibration and testing. Freeze both pipelines and compare them on the same labeled test inputs with paired outcomes, including contamination and small defects where available. Track recall, false negatives, precision, average precision and processing failures alongside CPU timing and peak memory on the same machine. The historical results above preserve the original evaluation.

## Station benchmark

Windows 11 on AMD Ryzen 5 4600H with approximately 15.4 GiB available to the runtime. Python 3.15.2, NumPy 2.5.5, Pillow 13.0.0, Django 6.1.3 and PostgreSQL 18.6. Each run used 10 warm-up requests followed by 100 sequential requests. The bottle benchmark cycled 21 contamination images at 900×900 after the official evaluation. The synthetic run cycled 25 fixtures at 160×160, including the corrupt file.

| Input | Inference p50 / p95 | Persisted inspection p50 / p95 | API round trip p50 / p95 | Throughput |
| --- | --- | --- | --- | --- |
| Bottle | 17.63 / 18.60 ms | 83.08 / 86.97 ms | 89.90 / 95.72 ms | 10.95 inspections/s |
| Synthetic | 2.02 / 2.32 ms | 9.30 / 10.08 ms | 16.41 / 17.84 ms | 61.59 inspections/s |

The in-process API time includes Django dispatch, image preview generation, inference, database commit and the immediate simulated ACK. Both normal-mode runs received 100 ACKs. The synthetic run recorded four ERROR rows due to repeated corrupt inputs. The bottle run recorded zero processing errors. Each bottle fault case was measured once with a 100 ms polling interval.

| Scenario | Result | Attempts | Duplicate receipts | Wall time |
| --- | --- | ---: | ---: | ---: |
| Delayed ACK | Acknowledged | 2 | 1 | 854 ms |
| ACK loss | Timeout | 3 | 2 | 1718 ms |
| Disconnected | Failed | 3 | 0 | 1719 ms |
| Duplicate delivery | Acknowledged | 1 | 1 | 91 ms |

The local JSON reports in `artifacts/` include `system-bottle-handoff.json`, `system-demo-handoff.json`, and `bottle-v1-report.json` with per-image checksums and scores. The archive, frozen model and per-image reports are ignored by Git.
