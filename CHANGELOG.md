# Changelog

All notable changes to **VisionLine Edge QA** are documented in this file. Prebuilt Windows x64 portable archives are published under [GitHub Releases](https://github.com/alexanderlopezz26/Visionline-edge/releases).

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
