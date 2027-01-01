# VisionLine Edge QA — Industrial Visual Inspection Station & Recipe Platform

[![VisionLine CI](https://github.com/alexanderlopezz26/Visionline-edge/actions/workflows/ci.yml/badge.svg)](https://github.com/alexanderlopezz26/Visionline-edge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/alexanderlopezz26/Visionline-edge)](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.14–3.15](https://img.shields.io/badge/Python-3.14%E2%80%933.15-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform: Windows x64](https://img.shields.io/badge/Portable-Windows%20x64-0078D6?logo=windows&logoColor=white)](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest)

**Idioma / Language:** [Español](README.md) · [English](README.en.md)

**VisionLine Edge QA** is a local industrial visual inspection station built with **Django**, **PostgreSQL 18**, and a **CPU anomaly detector** trained exclusively on normal parts. It provides multi-plant/station recipe management with normalized ROI masks, validation-gated model training with 1-click rollback, live drift monitoring, human exception review, and transactional ACK/retry tracking across a simulated IT/OT controller boundary. It ships with **full ES / EN internationalization** and a self-contained Windows x64 portable package.

---

## Key Capabilities

| Module | Description |
| --- | --- |
| **CPU Anomaly Detection (`v1` / `v2`)** | Normal-only calibration with frozen thresholds, single-decode `float32` photometric multiscale gradient detector (`v2`) with cached ROI masks, WebP previews (`ETag` + `immutable`), and fail-closed `ERROR` handling. |
| **Multi-Condition Industrial Validation (`manage.py run_validation`)** | Reproducible 4-split (`train` / `calibration` / `validation` / `test`) program with exact SHA-256 + pixel/dHash near-duplicate leakage blocking, quantitative `v1` vs `v2` comparison, full industrial metrics (AUROC, Precision, Recall, F1, FPR, FNR, FP/FN, P50/P95, throughput, availability), and explicit separation from the MVTec AD academic benchmark (`CC BY-NC-SA 4.0`). |
| **Plant, Camera & Commissioning Studio (`/plant/`)** | `Plant -> Area -> Line -> Station -> Equipment -> Camera` hierarchy, guided station commissioning (connection probe, test capture with sharpness/luma/contrast/clipping quality check, optical & lighting settings), extensible adapters (Replay, Static, USB UVC, RTSP, GigE Vision/GenICam) with honest hardware boundaries, normalized `[0..1]` ROIs, gated training (`F1`/`Recall`/`FPR`/`FNR`), approval & deployment audit trail, 1-click rollback, and drift retraining advisories. |
| **Dataset & Labeling Studio (`/datasets/`)** | Versioned SKU collections with license & provenance tracking, EXIF-stripped PNG/JPEG ingestion, normalized defect regions, SHA-256 + dHash cross-split duplicate guards, reproducible ZIP export with `manifest.json`, and an operator correction queue requiring explicit engineering approval (auto-retraining strictly disabled). |
| **Production, Quality & OT Center (`/operations/`)** | Shift performance (morning/afternoon/night), OK/NG yield, SVG defect Pareto analysis, PSI distribution-shift detection, SKU & station comparison, active model industrial metrics, **OPC 40100-1 (OPC UA for Machine Vision)** loopback test harness, **MQTT** events with offline queue/recovery, and audited dry-run commands. |
| **Station HMI, Replays & Exception Review (`/`, `/replays/`, `/review/`)** | Live 16×16 `<canvas>` anomaly heatmap, native `<dialog>` inspection detail drawer, direct PNG/JPEG upload, CSV/JSONL export, operator shortcuts (`Space`, `H`, `1`–`6`), transactional OT simulator, and human exception queue. |
| **Windows x64 Portable Build (ES / EN)** | Self-contained `VisionLine-Portable-Windows-x64.zip` bundling embedded CPython 3.14.11 and a native WebView2 system-tray launcher (`VisionLine.exe`). |

---

## Architecture

```mermaid
flowchart LR
    Launcher["Windows Tray Launcher\n(VisionLine.exe + WebView2)"] --> Django["Django HMI, Plant, Datasets\n& Quality Ops (/api/v1/ ES/EN)"]
    Browser["Operator & Engineer UI"] <--> Django
    Django --> Vision["CPU Anomaly Detector\nvision.py (v1 / v2 + ROIs)"]
    Django --> Cameras["Camera & Quality Adapters\ncamera_adapters.py (Replay/USB/RTSP/GigE)"]
    Django --> Datasets["Dataset Studio & Validation\ndataset_studio.py · validation_program.py"]
    Django --> Governance["Model Governance & Analytics\nplant_ops.py · model_governance.py · quality_analytics.py"]
    Django --> OT["OT & Industrial Protocols\ncontroller.py · industrial_io.py (OPC 40100-1 / MQTT)"]
    Django & Governance & OT <--> PG[("PostgreSQL 18\nInspections, Datasets, Models & Audit")]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for API contracts, [docs/architecture-map.html](docs/architecture-map.html) for the offline architecture map, [docs/industrial-platform.md](docs/industrial-platform.md) for plant features, [docs/industrial-validation.md](docs/industrial-validation.md) for the multi-condition validation program and hardware/protocol verification matrix, [docs/evaluation.md](docs/evaluation.md) for academic benchmark protocols, and [docs/datasets-manifest.md](docs/datasets-manifest.md) for dataset licensing.

---

## Empirical Evaluation — Academic Benchmark (MVTec AD bottle)

> **Scope & License Notice:** MVTec AD is licensed under **CC BY-NC-SA 4.0** (non-commercial). The figures below strictly represent a **reproducible academic benchmark** and do not claim general industrial performance or commercial dataset eligibility. See [docs/industrial-validation.md](docs/industrial-validation.md) for the MIT-licensed multi-condition validation suite and verified hardware/protocol boundaries.

Reproducible SHA-256 verified evaluation across **83 official MVTec AD bottle images** (CC BY-NC-SA 4.0; see [docs/evaluation.md](docs/evaluation.md)):

| Metric (frozen CPU model) | Result |
| --- | ---: |
| **AUROC** | **0.9444** |
| **Anomalies detected (calibrated threshold)** | **47 / 63** |
| **False positives on normals** | **1 / 20** |
| **CPU inference latency p95** | **18.60 ms** |
| **API + DB latency p95** | **95.72 ms** |

---

## Quick Start — Windows Portable (No Installation)

1. Download **`VisionLine-Portable-Windows-x64.zip`** and its `.sha256` checksum from [GitHub Releases](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest).
2. Extract the full folder and run **`VisionLine.exe`**.
3. Configure PostgreSQL 18 in the first-run wizard (DPAPI-encrypted credentials) and open the station (`/`) or plant studio (`/plant/`).

---

## Quick Start — Development from Source

Requires **CPython 3.15.2** (Windows x64) and **PostgreSQL 18**:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\ABRIR-VISIONLINE.cmd
```

Run with **Docker Compose** (PostgreSQL 18 + web + worker) or zero-config **SQLite**:

```powershell
docker compose up --build
# Or locally with SQLite:
$env:VISIONLINE_DB_ENGINE = "sqlite"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

Run the decoupled station clock, test suite, or latency benchmark:

```powershell
.\.venv\Scripts\python.exe manage.py runstation
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py benchmark artifacts/system-demo-report.json --samples 100 --warmup 10
```

---

## REST API (`/api/v1/`)

| Method | Route | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/api/v1/inspections/`, `/export/?format=csv\|jsonl`, and `/inspections/{key}/` | Submit idempotent inspection, export CSV/JSONL audit logs, and read detail |
| `GET` | `/api/v1/station/status/?include=inspections`, `/inputs/`, `/metrics/` | Combined station state + recent inspections, input listing, and aggregate metrics |
| `POST` | `/api/v1/station/commands/` | Start/stop replay or change simulated controller scenario |
| `GET`, `POST` | `/api/v1/plant/profiles/`, `/recipes/`, `/overview/` | Manage plants, stations, and recipes |
| `GET`, `POST` | `/api/v1/plant/devices/discover/`, `/profiles/{key}/probe/`, `/test-capture/` | Local replay & UVC device discovery, connection probe, test capture with preview, and optical quality check |
| `POST` | `/api/v1/plant/recipes/{key}/zones/`, `/train/`, `/activate/`, `/rollback/` | Configure ROIs, run gated training (`F1`/`Recall`/`FPR`/`FNR`), deploy, and rollback |
| `GET`, `POST` | `/api/v1/plant/models/{key}/approve/`, `/deploy/`, `/models/compare/` | Approve, deploy, and compare model versions by recipe, SKU, and station |
| `GET`, `POST` | `/api/v1/datasets/`, `/samples/`, `/import-directory/`, `/bump-version/`, `/export/`, `/corrections/` | Manage datasets, visual region annotator, bulk folder import, reproducible ZIP export, and approved operator corrections |
| `GET`, `POST` | `/api/v1/industrial/status/`, `/opcua/command/`, `/opcua/selftest/`, `/mqtt/publish/` | Dry-run OPC 40100-1 (Machine Vision) 11-step self-test, commands, and MQTT offline recovery |
| `GET`, `POST` | `/api/v1/operations/summary/`, `/api/v1/validation/run/`, and `/api/v1/plant/drift/` | Production & Quality Center analytics (shifts, Pareto, trends, PSI, multi-condition benchmark, drift) |

---

## CI, Scope & License

- **CI (`.github/workflows/ci.yml`)**: runs **Ruff**, `pip check`, Django checks/migrations against **PostgreSQL 18**, Playwright Chromium E2E + `pytest` with coverage (`pytest-cov`), and Windows x64 portable smoke tests. See [docs/ci-cd.md](docs/ci-cd.md).
- **Scope**: the CPU detector assumes stable lighting and aligned parts; all controller outputs run as a safe local dry-run simulator bound to `127.0.0.1`.
- **Web / Docker HTTPS deployment**: behind a TLS reverse proxy (Hugging Face Spaces, Render, AWS ALB, or Nginx), set `VISIONLINE_DEPLOYMENT_MODE=web`, `VISIONLINE_HTTPS_ONLY=1`, `VISIONLINE_ALLOWED_HOSTS=<your-domain>`, and `DATABASE_URL=postgresql://...` (supports `${PORT:-8000}`, direct PNG/JPEG upload inspection via `POST /api/v1/inspections/upload/`, query filters/pagination, `manage.py seed_demo`, Bandit SAST in CI, and `.github/workflows/deploy-web.yml`; defaults to `local` and `0` for portable builds).

See [CHANGELOG.md](CHANGELOG.md) and [SECURITY.md](SECURITY.md). Released under the [MIT License](LICENSE).
