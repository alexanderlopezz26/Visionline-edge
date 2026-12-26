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
| **Plant & Recipe Studio (`/plant/`)** | Plant/line/station/recipe hierarchy, normalized `[0..1]` visual ROI and exclusion masks, validation-gated training (`F1`/`FPR`), versioned deployment, 1-click rollback, and cached drift telemetry with SPC series. |
| **Station HMI & Live Anomaly Heatmap** | Interactive 16×16 `<canvas>` anomaly heatmap overlay with opacity slider, native `<dialog>` inspection detail drawer, CSV/JSONL audit export, operator shortcuts (`Space`, `H`, `1`–`4`), and View Transitions. |
| **IT/OT Controller Boundary** | Local controller simulator (`Normal ACK`, `Disconnected`, timeouts) with UUID deduplication, bounded retries, and transactional PostgreSQL 18 audit logs. |
| **Exception Review Queue (`/review/`)** | Human disposition of `FAIL` and `ERROR` inspections preserving original machine decisions, previews, scores, and audit trail. |
| **Windows x64 Portable Build (ES / EN)** | Self-contained `VisionLine-Portable-Windows-x64.zip` bundling embedded CPython 3.14.11 and a native WebView2 system-tray launcher (`VisionLine.exe`). |

---

## Architecture

```mermaid
flowchart LR
    Launcher["Windows Tray Launcher\n(VisionLine.exe + WebView2)"] --> Django["Django HMI, Plant Studio\n& /api/v1/ (ES/EN)"]
    Browser["Operator & Engineer UI"] <--> Django
    Django --> Vision["CPU Anomaly Detector\nvision.py (v1 / v2 + ROIs)"]
    Django --> Plant["Recipe, Training & Drift\nplant_ops.py (Gate & Rollback)"]
    Django --> Station["Station & Replay Clock\nstation.py · replays.py · runstation"]
    Station --> PLC["Simulated OT Controller\ncontroller.py (ACK / Retry / Dedup)"]
    Django & Station & Plant <--> PG[("PostgreSQL 18\nInspections, Models & Audit")]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for API contracts, [docs/architecture-map.html](docs/architecture-map.html) for the offline architecture map, [docs/industrial-platform.md](docs/industrial-platform.md) for plant features, [docs/evaluation.md](docs/evaluation.md) for full evaluation protocols, and [docs/datasets-manifest.md](docs/datasets-manifest.md) for dataset provenance.

---

## Empirical Evaluation (MVTec AD bottle)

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
| `POST` | `/api/v1/plant/recipes/{key}/zones/`, `/train/`, `/activate/`, `/rollback/` | Configure ROIs, run gated training, deploy, and rollback |
| `GET` | `/api/v1/plant/drift/` | Luminance, contrast, and reject-rate drift telemetry |

---

## CI, Scope & License

- **CI (`.github/workflows/ci.yml`)**: runs **Ruff**, `pip check`, Django checks/migrations against **PostgreSQL 18**, Playwright Chromium E2E + `pytest` with coverage (`pytest-cov`), and Windows x64 portable smoke tests. See [docs/ci-cd.md](docs/ci-cd.md).
- **Scope**: the CPU detector assumes stable lighting and aligned parts; all controller outputs run as a safe local dry-run simulator bound to `127.0.0.1`.
- **Web / Docker HTTPS deployment**: behind a TLS reverse proxy (Hugging Face Spaces, Render, AWS ALB, or Nginx), set `VISIONLINE_DEPLOYMENT_MODE=web`, `VISIONLINE_HTTPS_ONLY=1`, `VISIONLINE_ALLOWED_HOSTS=<your-domain>`, and `DATABASE_URL=postgresql://...` (supports `${PORT:-8000}`, direct PNG/JPEG upload inspection via `POST /api/v1/inspections/upload/`, query filters/pagination, `manage.py seed_demo`, Bandit SAST in CI, and `.github/workflows/deploy-web.yml`; defaults to `local` and `0` for portable builds).

See [CHANGELOG.md](CHANGELOG.md) and [SECURITY.md](SECURITY.md). Released under the [MIT License](LICENSE).
