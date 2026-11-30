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

## Synthetic patch-scale experiment

Run `python -m visionline.experiment artifacts/patch-study.json` with a new report path. The command generates its own fixtures and keeps them separate from MVTec. Both scores fit the same 29 normals and calibrate on the same seven separate normals. Each of 12 held-out synthetic captures is scored unmodified, with a 3 × 3 pixel dark blemish, and with a 12 × 8 pixel lower-contrast region. The resulting 36 inputs share the same generator, and each test trio shares a part. The reported rates describe these fixtures.

The baseline takes the root mean square of the four highest patch distances on the 8 × 8 pixel grid. The candidate also scores 4 × 4 pixel patches from the same decoded image and uses the larger of the two scores. Each model uses the first representable value above its own largest normal calibration score. The candidate remains available through the experiment command.

| Metric | Baseline | Two scales |
| --- | ---: | ---: |
| Recall on all anomaly inputs | 2/24 | 6/24 |
| False negatives | 22/24 | 18/24 |
| False positives | 1/12 | 3/12 |
| Precision | 2/3 | 6/9 |
| Small blemishes detected | 1/12 | 3/12 |
| Lower-contrast regions detected | 1/12 | 3/12 |
| AUROC | 0.6007 | 0.5920 |
| Average precision | 0.7002 | 0.6988 |
| Scoring p95 | 3.81 ms | 6.51 ms |
| Peak traced scoring allocations | 850,226 B | 899,687 B |

Both scored all 36 images with zero processing errors on Windows x64 with Python 3.15.2 and NumPy 2.5.5. Timing includes decoding and feature extraction. The separate allocation trace covers allocations visible to `tracemalloc` during scoring, excluding process RSS and fitted model storage. The candidate recovered four additional synthetic cases at its calibrated threshold, flagged two additional normals, and slightly reduced both ranking metrics. The station retains the baseline. A decision to change it requires separate labeled captures representative of the target parts and imaging conditions.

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
