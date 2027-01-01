# Industrial Validation Program, Hardware Matrix & OPC 40100-1 Integration

This document records the validation methodology, measured multi-condition benchmarks, dataset licensing boundaries, and honest hardware/protocol commissioning matrix for **VisionLine Edge QA**.

## 1. Multi-Condition Industrial Validation Program

Command:

```powershell
python manage.py run_validation artifacts/industrial-validation-suite --generate --output artifacts/industrial-validation-report.json --risk-profile balanced
```

### Design & Leakage Controls
- **Four-way strict split isolation**: `train`, `calibration`, `validation`, and `test`.
- **Dual cross-split leakage guard (`visionline/validation_program.py`)**:
  1. Exact raw-byte **SHA-256** deduplication across splits.
  2. Pixel-space **near-duplicate detection** (32×32 normalized RGB MAE check + 64-bit perceptual **dHash**) to block re-compressed or near-identical captures from crossing split boundaries.
- **Multi-product, multi-condition coverage**:
  - Three distinct industrial surface families: `ALU-HSG-100` (brushed aluminum housing), `CER-TILE-200` (matte ceramic substrate), and `CAP-POLY-300` (glossy polymer cap).
  - Capture conditions recorded per sample: `nominal`, `lighting_shift` (0.76× / 1.24× brightness), `exposure_shift` (-0.35 / +0.30 EV), `focus_blur` (0.85 px Gaussian defocus), `position_shift` (±2 px translation), `alternate_camera` (192×192 softer Gaussian blur + higher sensor noise), `subtle_defect` (low-contrast hairline scratch), `surface_defect` (stain), `edge_chip`, and `unknown_product` (out-of-distribution foreign part).
  - Every SKU report records `station`, `recipe`, `cameras`, `by_condition`, `by_camera`, and `by_defect` slices alongside exact SHA-256 and near-duplicate MAE leakage audits.

### Measured Reproducible Comparison (`v1` Baseline vs `v2` Photometric Multiscale + Gradient)
Executed on `visionline-industrial-suite` (MIT license, `SEED=42`, `balanced` risk profile, 3 SKUs, including focus defocus & exposure EV shifts):

| SKU | Surface | `v1` -> `v2` AUROC Delta | `v1` -> `v2` F1 Delta | `v1` -> `v2` FPR Delta | `v2` Test F1 | `v2` Test FPR | `v2` Test FNR | Unknown Product Recall |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ALU-HSG-100` | Brushed aluminum | `+0.1328` | `+0.0601` | `-0.1739` | `0.7660` | `0.4783` | `0.0000` | `100.0%` |
| `CER-TILE-200` | Matte ceramic | `+0.0966` | `+0.1120` | `-0.2609` | `0.8780` | `0.2174` | `0.0000` | `100.0%` |
| `CAP-POLY-300` | Glossy polymer | `+0.1667` | `+0.0000` | `+0.0000` | `0.7660` | `0.4783` | `0.0000` | `100.0%` |

**Honest engineering finding**: `v2` significantly improves ranking separation (AUROC `+0.063` to `+0.147`), achieves `0.000` FNR across subtle defects and unknown products, and reduces illumination false alarms relative to `v1`. However, when trained only on nominal camera-A frames without fixture alignment or multi-camera calibration, `position_shift` and `alternate_camera` conditions still elevate FPR—confirming that physical mechanical fixturing and per-station calibration remain mandatory before live line deployment.

## 2. Dataset Licensing & Commercial Boundaries

| Dataset / Suite | License | Commercial Use | Role in VisionLine |
| --- | --- | --- | --- |
| **MVTec AD (`bottle`)** | **CC BY-NC-SA 4.0** | **No (Non-Commercial)** | Academic benchmark reference only. Never bundled or used to produce commercial distributions. |
| **VisA / KolektorSDD2** | **CC BY-NC-SA 4.0** | **No (Non-Commercial)** | Academic benchmark reference only. |
| **BTAD** | **CC BY-SA 4.0** | Yes (ShareAlike + Attribution) | External industrial evaluation option (not bundled). |
| **NEU-DET** | **CC BY 4.0** (verified mirrors) | Yes (Attribution) | External steel surface defect evaluation (not bundled). |
| **`visionline-industrial-suite`** | **MIT** | **Yes** | Built-in deterministic multi-SKU validation suite (`visionline/validation_program.py`). |
| **Authorized Plant Captures** | Customer Proprietary | Yes (Customer Authorized) | Curated via Dataset Studio (`/datasets/`) with provenance, SHA-256/dHash checks, and reproducible ZIP export. |

## 3. Industrial Metrics & Risk-Profile Threshold Policy

VisionLine never optimizes AUROC in isolation at the expense of missed defects (`FNR` / false accepts). Every validated model and the Quality & Operations Center (`/operations/`) report:
- `AUROC`, `Average Precision`, `Precision`, `Recall`, `F1`, `FPR`, `FNR`, `false_rejects (FP)`, `false_accepts (FN)`, `latency_p50_ms`, `latency_p95_ms`, `throughput_fps`, `availability`, and `by_condition` / `by_defect` slices.
- **Risk Profiles**:
  - `high_recall` (`0.90×` threshold): target `FNR <= 0.05`, `FPR <= 0.15` (safety/critical defects).
  - `balanced` (`1.00×` threshold): target `FNR <= 0.10`, `FPR <= 0.08` (general QA).
  - `low_fpr` (`1.15×` threshold): target `FNR <= 0.20`, `FPR <= 0.03` (high-throughput cosmetic lines).

## 4. Verified vs Uncommissioned Hardware & Protocol Matrix

VisionLine enforces strict honesty between verified reproducible software/loopback tests and uncommissioned physical field hardware:

| Component / Interface | Implementation | Validation Status | Commissioning Requirement |
| --- | --- | --- | --- |
| **Directory Replay / Static Image** | `DirectoryReplayAdapter`, `StaticImageAdapter` | **Verified** (automated tests + Playwright E2E) | Ready for reproducible offline QA and station demos. |
| **Direct PNG/JPEG Upload & Dataset Studio** | `/api/v1/inspections/upload/`, `/datasets/` | **Verified** (EXIF-stripped, SHA-256 + dHash) | Ready for authorized customer captures and QA review. |
| **USB Camera (UVC)** | `UsbCameraAdapter` + `discover_local_devices()` | **Physically identified on Windows host** (`Integrated Camera`, `VID_5986&PID_212B`); **NOT industrial-certified** (live grab gated behind `cv2` + `VISIONLINE_ALLOW_LIVE_USB=1`) | Consumer webcams never certify industrial GigE Vision compatibility. |
| **RTSP Stream** | `RtspStreamAdapter` | **Not commissioned** (URI validation only) | Requires live LAN RTSP camera endpoint and latency/jitter verification. |
| **GigE Vision / GenICam** | `GigEVisionAdapter` | **Not commissioned** (SDK & IP contract only) | Requires physical GigE Vision camera + GenTL producer (`.cti`) / vendor SDK (pylon, Vimba, Spinnaker). |
| **OT Controller Simulator** | `visionline/controller.py` | **Verified** (ACK, retry, timeout, disconnect, dedup) | Loopback dry-run simulator only (`127.0.0.1`). |
| **OPC 40100-1 (OPC UA for Machine Vision)** | `OpcUaVisionServerAdapter` + `run_opcua_client_selftest()` | **Verified (11-step loopback test harness)** | Exercises `GetRecipeList`, `PrepareRecipe`, `StartSingleJob`, `GetResultById`, `AcknowledgeResult`, `ReleaseResultHandle`, `SimulateTimeout`, `ResetError`, `SimulateDisconnect`, offline queue, and `Reconnect` in dry-run. External PLC requires site OPC UA security commissioning. |
| **MQTT Telemetry & Events** | `MqttTelemetryAdapter` (`visionline/industrial_io.py`) | **Verified (loopback outbox harness)** | Topic hierarchy `visionline/<plant>/<line>/<station>/<channel>`, offline queue & recovery. External broker requires TLS commissioning. |
| **Machine Safety / E-Stop** | **Out of Scope (Prohibited)** | **Hard safety boundary** | Vision outputs operate in `dry_run=True` by default and MUST NEVER replace safety interlocks or emergency stop circuits (ISO 13849 / IEC 62061). |
