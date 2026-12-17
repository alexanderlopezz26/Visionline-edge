# Industrial Plant Configuration, Visual ROIs, Model Lifecycle & Drift Monitoring

## 1. Problem Solved
Industrial plants operate multiple lines, stations, and product SKUs under shifting illumination and background fixtures. Hardcoding a single replay folder and model file per server instance forces code/environment changes on every changeover, causes background false positives, and lacks safe model governance.

## 2. Architecture & Data Model
- **`PlantProfile`** (`visionline/models.py`): models `plant -> area -> line -> station -> equipment -> camera`, capture `source_type` (`directory_replay`, `static_image`, `video_file`, `usb_camera`, `rtsp_stream`, `gige_vision`), `source_uri`, and `camera_params`. Source verification explicitly distinguishes verified local replay directories from unverified physical cameras requiring hardware commissioning.
- **`InspectionRecipe`**: binds a product SKU (`product_code`), `inspection_type`, normalized `zones` (`[0.0, 1.0]` `include`/`exclude` masks), `risk_profile` (`high_recall`, `balanced`, `low_fpr`), optional `threshold_override`, and safety flag `plc_dry_run=True` (default). Recipes can be created, duplicated, edited, and activated live without restarting the server.
- **`ModelVersion`**: tracks per-recipe trained artifacts with SHA-256 checksums, dataset provenance, per-class metrics (`f1`, `recall`, `precision`, `auroc`, `average_precision`, `fpr`, `fnr`, `inference_ms_p95`, `by_class`), `validation_gate`, and lifecycle `status` (`draft`, `validated`, `deployed`, `archived`, `rejected`).
- **`Inspection` telemetry**: persists `recipe`, `model_version_record`, and photometric `telemetry` (`mean_luma`, `std_luma`, `threshold_margin`, `zone_count`, `source_resolution`) for drift monitoring.

## 3. Vision Engine `v2` (`roi-photometric-multiscale-grad/v2`)
Preserves 100% compatibility with frozen `v1` models while adding:
- **Normalized ROI & Exclusion Masks**: coordinates in `[0.0, 1.0]` projected onto the patch grids (`16×16` coarse, `32×32` fine, `128×128` photometric mask), invariant to source image resolution or aspect ratio. Fails closed if the mask excludes 100% of the frame.
- **Photometric Normalization + Sobel Gradients + Multiscale Patches**: robust median/IQR exposure normalization combined with `8×8` + `4×4` RGB and Sobel gradient descriptors, normalized per scale at calibration.

### Measured Benchmark: `v1` Baseline vs `v2` on MVTec AD `bottle` (83 real test images)
*Note: MVTec AD is CC BY-NC-SA 4.0 and used strictly for local non-commercial benchmarking.*

| Condition | Protocol | AUROC | AP | Precision | Recall | F1 | FPR | FNR | CPU p95 | `broken_large` | `broken_small` | `contamination` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Clean test set | `v1` baseline | 0.9444 | 0.9836 | 0.979 | 0.746 | 0.847 | 0.050 | 0.254 | 18.45 ms | 85.0% | 77.3% | 61.9% |
| Clean test set | **`v2`** | **0.9921** | **0.9973** | **1.000** | **0.778** | **0.875** | **0.000** | **0.222** | **22.26 ms** | **95.0%** | **90.9%** | **47.6%** |
| Illumination ±28% | `v1` baseline | 0.7024 | 0.8813 | 0.753 | 0.968 | 0.847 | 1.000 | 0.032 | 17.00 ms | 100.0% | 90.9% | 100.0% |
| Illumination ±28% | **`v2`** | **0.9381** | **0.9807** | **0.917** | **0.873** | **0.894** | **0.250** | **0.127** | **21.24 ms** | **100.0%** | **100.0%** | **61.9%** |

## 4. Training, Validation Gate, Rollback & Drift Monitoring
1. **Leakage Prevention**: SHA-256 content checks reject any training/calibration image appearing in the independent validation split.
2. **Blocking Validation Gate**: models without an independent labeled validation split (`good` + defect) or failing `min_f1` / `min_recall` / `max_fpr` are marked `rejected` and blocked from deployment (`HTTP 400`).
3. **1-Click Rollback**: restores the previous validated `archived` version atomically after verifying its SHA-256 checksum on disk.
4. **Drift Monitoring**: tracks luminance/contrast z-scores vs the model's training `photometric_baseline`, recent fail rate, operator-confirmed `false_reject_rate`, and surfaces borderline captures (`±15%` around threshold) for human review. Automatic retraining on unverified data is intentionally disabled.

## 5. Limits & Physical Commissioning Notes
- Validated with automated tests, MVTec AD `bottle` offline benchmark, synthetic multi-condition fixtures, and Playwright E2E browser runs.
- Live USB/RTSP/GigE Vision cameras and physical PLC actuators are **not** verified without physical hardware and site industrial safety commissioning; PLC outputs remain in dry-run simulation mode by default.
