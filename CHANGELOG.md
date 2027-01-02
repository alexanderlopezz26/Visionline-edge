# Changelog

All notable changes to **VisionLine Edge QA** are documented in this file. Prebuilt Windows x64 portable archives are published under [GitHub Releases](https://github.com/alexanderlopezz26/Visionline-edge/releases).

## v0.10.1 — 2027-01-01

### Fixed
- **WebView2 HTTP 4xx/5xx Overlay Handling (`launcher/Program.cs`)**: restricted the generic `"Station connection interrupted"` overlay to genuine network failures (`args.HttpStatusCode == 0`), allowing localized HTTP 503 database recovery and HTTP 403/404 views to render directly inside the desktop window.
- **Cloudflare Authenticode Verification, Startup Logging & Reverse-Proxy Headers (`visionline/remote_access.py`, `visionline_server.py`, `Dockerfile`)**: preferred `pwsh` and stripped `PSModulePath` when invoking legacy `powershell.exe` for `cloudflared.exe` signature checks, initialized server file logging before environment/cluster bootstrap so DPAPI quarantine and managed-PG warnings are captured, and added Waitress `--trusted-proxy` flags in `Dockerfile` for reverse-proxy `VISIONLINE_HTTPS_ONLY=1` deployments.

### Added
- **Supply Chain & Release Integrity (`.github/workflows/release.yml`, `scripts/build_portable_windows.ps1`, `SECURITY.md`)**: added CycloneDX 1.5 SBOM (`VisionLine-sbom.cdx.json`) and GitHub Actions build provenance attestation (`actions/attest-build-provenance`), documented Windows SmartScreen & SHA-256 verification in `README-PORTABLE.txt`, and updated supported version metadata in `SECURITY.md`.

## v0.10.0 — 2027-01-01

### Added
- **Multi-Condition Focus & Exposure Stress + Camera Slices (`visionline/validation_program.py`, `POST /api/v1/validation/run/`)**: added `focus_blur` (Gaussian defocus) and `exposure_shift` (EV shifts) test conditions, `by_camera` / `station` / `recipe` metadata in validation reports, and an interactive **Multi-Condition Benchmark & Dataset License Compliance** panel in `/operations/`.
- **Cross-Platform Device Discovery & Live Commissioning Capture Preview (`visionline/camera_adapters.py`, `/plant/`)**: zero-subprocess Windows UVC camera discovery (`winreg` `KSCATEGORY_VIDEO_CAMERA`) + Linux `/dev/video*` + local replay folder discovery (`GET /api/v1/plant/devices/discover/`), station profile selector dropdown, and persisted PNG test-capture preview (`GET /api/v1/plant/profiles/{key}/test-capture/image/`).
- **Visual Dataset Studio Annotator, Bulk Import, Versioning & Training Bridge (`/datasets/`, `visionline/dataset_studio.py`)**: click-to-inspect `<canvas>` defect region editor, authorized directory bulk import (`POST /api/v1/datasets/{key}/import-directory/`), custom defect category creation (`/categories/`), version bump snapshots (`/bump-version/`), direct training path handoff into `/plant/` (supporting explicit `train/good` + `calibration/good` + `validation/` splits), and contextual correction link from `/review/<id>/`.
- **Cross-SKU / Station Model Comparison UI & OPC 40100-1 11-Step Self-Test**: added side-by-side Model Comparison table with SKU filter in `/plant/`, `PublishError` + `SimulateTimeout` + `run_opcua_client_selftest()` (`POST /api/v1/industrial/opcua/selftest/`), Operations Center time-window selector (`24h`/`7d`/`30d`), chronological reject-rate SVG trend chart, actionable Review Queue KPI link, and `aria-busy` microinteraction states.

## v0.9.0 — 2026-12-26

### Added
- **Multi-Condition Industrial Validation Program (`visionline/validation_program.py`, `manage.py run_validation`)**: 4-split (`train`/`calibration`/`validation`/`test`) validation runner with exact SHA-256 and near-duplicate MAE/dHash cross-split leakage guards, MIT-licensed multi-SKU suite (`ALU-HSG-100`, `CER-TILE-200`, `CAP-POLY-300`), quantitative `v1` vs `v2` comparison, full industrial metrics (AUROC, AP, Precision, Recall, F1, FPR, FNR, FP/FN, P50/P95 latency, throughput, availability, per-condition breakdown), risk-profile thresholds, and explicit separation from the non-commercial MVTec AD academic benchmark (`CC BY-NC-SA 4.0`).
- **Extensible Camera Adapters & Guided Station Commissioning (`visionline/camera_adapters.py`, `/plant/`)**: `DirectoryReplayAdapter`, `StaticImageAdapter`, `UsbCameraAdapter`, `RtspStreamAdapter`, and `GigEVisionAdapter` with honest hardware commissioning boundaries, optical/exposure/gain/focus/lighting parameters, image quality diagnostics (`assess_image_quality`), and a 6-step commissioning checklist (`/api/v1/plant/profiles/{key}/probe/`, `/test-capture/`).
- **Dataset & Labeling Studio (`/datasets/`, `visionline/dataset_studio.py`)**: versioned SKU collections (`DatasetCollection`, `DatasetSample`), EXIF-stripped image upload, normalized `[0..1]` defect regions, SHA-256 + dHash cross-split duplicate blocking, reproducible ZIP bundle export (`manifest.json` + `X-Dataset-SHA256`), and an `OperatorCorrection` approval workflow preventing unapproved auto-retraining.
- **Model Lifecycle Governance (`visionline/model_governance.py`)**: explicit QA model approval (`approved` status + `ModelDeploymentEvent` audit trail), `max_fnr` validation gate, recipe/SKU/station model comparison (`/api/v1/plant/models/compare/`), and evidence-based retraining advisories (`auto_retrain_disabled=True`).
- **Industrial Protocol Integration (`visionline/industrial_io.py`)**: **OPC 40100-1 (OPC UA for Machine Vision)** state machine and method harness (`GetRecipeList`, `PrepareRecipe`, `StartSingleJob`, `GetResultById`, `AcknowledgeResult`, `ReleaseResultHandle`, disconnect/recovery), **MQTT** event/telemetry publisher with offline outbox queuing and recovery, physical PLC adapter contract, `IndustrialCommandAudit` persistence, dry-run default, and machine safety boundary enforcement.
- **Production & Quality Supervision Center (`/operations/`, `visionline/quality_analytics.py`)**: shift breakdown, OK/NG yield, availability, P50/P95 latency, throughput, SVG defect Pareto analysis, PSI distribution-shift detector, SKU & station comparison, active model industrial metrics, and interactive OPC 40100-1 / MQTT workbench—fully localized in ES/EN and responsive across `360px`–`1440px` in light and dark modes.
- Added [docs/industrial-validation.md](docs/industrial-validation.md) documenting the validation program, dataset licensing boundaries, and verified vs uncommissioned hardware/protocol matrix.

## v0.8.1 — 2026-12-26

### Security
- Changed inspection preview `Cache-Control` from `public` to `private, max-age=31536000, immutable` with `Vary: Cookie` to prevent cross-user CDN/proxy cache leaks over Cloudflare Tunnel.
- Neutralized CSV formula injection (`=`, `+`, `-`, `@`, tab/CR/full-width prefixes) in `/api/v1/inspections/export/` and added strict integer validation for `?limit=`.
- Blocked `NaN` / out-of-range `[0.0, 1.0]` validation-gate overrides (`min_f1`, `min_recall`, `max_fpr`) in `/api/v1/plant/recipes/{key}/train/`.
- Hardened `remote_auth`: trust `CF-Connecting-IP` only when remote tunnel mode is active, enforce bounded memory pruning on rate-limit buckets, and require HTTPS on redirects when serving HTTPS.
- Hardened `Dockerfile` (non-root `appuser`, Waitress WSGI server, `.dockerignore`, dynamic `${PORT:-8000}`, `VISIONLINE_DEPLOYMENT_MODE=web`) and removed default weak passwords from `docker-compose.yml`.
- Standardized `VISIONLINE_HTTPS_ONLY=1` (`SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, HSTS preload, `Permissions-Policy`, `Cross-Origin-Opener-Policy`), added `VISIONLINE_DEPLOYMENT_MODE=web`, `VISIONLINE_ALLOWED_HOSTS` / `RENDER_EXTERNAL_HOSTNAME`, PostgreSQL `DATABASE_URL` parsing, `/readyz/`, and WhiteNoise `CompressedStaticFilesStorage`.
- Added real image upload inspection endpoint (`POST /api/v1/inspections/upload/` with EXIF stripping and WebP previews), filtering/pagination (`?decision=`, `?q=`, `?limit=`, `?offset=`) on `/api/v1/inspections/`, idempotent `manage.py seed_demo`, skeleton shimmer CSS, Bandit SAST in CI, and optional `.github/workflows/deploy-web.yml`.
- Wired direct PNG/JPEG file upload inspection UI directly into `station.html` and `station.js` with live decision/score/latency readout and automatic station refresh.
- Added bounded per-IP upload rate limiting (`429 Too Many Requests`, max 20 uploads / 5 min) on `POST /api/v1/inspections/upload/` plus collapsible 3-step quick-start guide and public demo sandbox notice in `station.html`.
- Redesigned appearance controls with a 3-state segmented control (System / Light / Dark) and circular `document.startViewTransition()` clip-path reveal, fixed dark-mode preview checkerboard rendering and telemetry alignment, and refined mobile header ergonomics.

## v0.8.0 — 2026-12-26

### Added
- Live 16×16 `<canvas>` anomaly heatmap overlay on the inspection viewer with toggle (`H`) and opacity slider.
- Native top-layer `<dialog>` inspection detail drawer (click or `Enter` on any history row) showing preview, heatmap, photometric telemetry, delivery status, and direct links to JSON/review.
- Structured inspection audit export endpoint (`/api/v1/inspections/export/?format=csv|jsonl`) with 1-click download actions in the HMI.
- Multi-environment deployment support: `VISIONLINE_DB_ENGINE=sqlite` / `DATABASE_URL` zero-config mode, `Dockerfile`, and `docker-compose.yml` (PostgreSQL 18 + web + `runstation` worker).
- Operator keyboard shortcuts (`Space` start/stop replay, `H` toggle heatmap, `1`–`4` switch views) and cross-document CSS View Transitions.

### Performance
- Eliminated per-poll model disk reloads in `compute_drift_summary()` by reusing cached `station.get_detector()` plus state-keyed drift memoization and SPC telemetry series.
- Single-decode CV inference (`Detector.inspect_image`), single-pass `float32` photometric normalization + Sobel gradient in `PROTOCOL_V2`, cached ROI zone masks, and WebP previews with `ETag` + `Cache-Control: immutable` (`304 Not Modified`).
- Added PostgreSQL `CONN_MAX_AGE=60` + `CONN_HEALTH_CHECKS=True`, database indexes (`0006_performance_indexes.py`), combined `status/?include=inspections` polling with adaptive backoff/visibility pause, and DOM-diffed history table updates.

### Fixed
- Fixed intermittent Windows portable launcher `--self-test` failure when generated `--control-token` started with `-` (now hex-encoded and passed as `--control-token=<value>`).

## v0.7.1 — 2026-12-23

### Added
- MIT `LICENSE`, `SECURITY.md`, `.gitattributes`, Ruff configuration in `pyproject.toml`, and automated tag-triggered Windows x64 portable release workflow (`.github/workflows/release.yml`).
- Explicit build-time guard in `scripts/build_portable_windows.ps1` preventing internal development documents or `.github` metadata from entering the portable payload.
- Bilingual `README.md` (Spanish) and `README.en.md` (English) with Mermaid architecture diagram, verified `/api/v1/` endpoints, and MVTec AD empirical evaluation results.

### Improved
- Added `ruff check .` and `pytest-cov` coverage reporting to CI and updated `actions/upload-artifact` to `v7`.

## v0.7.0 — 2026-12-18

### Added / Improved
- Full ES / EN internationalization across the station HMI, plant studio, localized HTTP 503 recovery, and native Windows tray launcher (`VisionLine.exe`).

## v0.6.0 — 2026-12-17

### Added / Improved
- Multi-plant / line / station / recipe hierarchy (`/plant/`), normalized `[0..1]` visual ROI and exclusion masks, photometric multiscale gradient detector (`v2`), validation-gated training, 1-click model rollback, and live drift monitoring.
- Self-contained Windows x64 portable package (`VisionLine-Portable-Windows-x64.zip`).
