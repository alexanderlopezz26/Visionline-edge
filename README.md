# VisionLine Edge QA — Estación de Inspección Visual Industrial y Gestión de Recetas

[![VisionLine CI](https://github.com/alexanderlopezz26/Visionline-edge/actions/workflows/ci.yml/badge.svg)](https://github.com/alexanderlopezz26/Visionline-edge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/alexanderlopezz26/Visionline-edge)](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.14–3.15](https://img.shields.io/badge/Python-3.14%E2%80%933.15-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform: Windows x64](https://img.shields.io/badge/Portable-Windows%20x64-0078D6?logo=windows&logoColor=white)](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest)

**Idioma / Language:** [Español](README.md) · [English](README.en.md)

**VisionLine Edge QA** es una estación local de inspección visual industrial construida con **Django**, **PostgreSQL 18** y un detector de anomalías en **CPU** (entrenado solo con piezas normales). Permite gestionar plantas, líneas y recetas con máscaras ROI normalizadas, entrenar y desplegar versiones de modelo bajo puertas de validación con rollback en 1 clic, monitorear *drift*, revisar excepciones humanas y trazar cada entrega ACK/reintento contra un controlador simulado. Incluye **interfaz bilingüe completa (Español / English)** y distribución portable para Windows x64.

---

## Capacidades principales

| Módulo | Descripción |
| --- | --- |
| **Detección de anomalías en CPU (`v1` / `v2`)** | Calibración solo con piezas normales, umbral congelado, detector fotométrico multiescala + gradiente (`v2`) en `float32` con decodificación única, caché de máscaras ROI y ejecución *fail-closed* ante imágenes corruptas (`ERROR`). |
| **Estudio de planta y recetas (`/plant/`)** | Jerarquía planta/línea/estación/receta, zonas visuales ROI y exclusión normalizadas `[0..1]`, entrenamiento con puerta de validación (`F1`/`FPR`), despliegue versionado, rollback y monitoreo de *drift* cacheado con serie SPC. |
| **Estación HMI y mapa de calor en vivo** | Overlay `<canvas>` de mapa de calor 16×16 con opacidad regulable, drawer lateral nativo (`<dialog>`) de detalle de inspección, exportación CSV/JSONL, atajos de operador (`Space`, `H`, `1`–`4`) y *View Transitions*. |
| **Frontera IT/OT y trazabilidad** | Simulador de controlador con escenarios `Normal ACK`, `Disconnected` y timeouts; deduplicación por UUID, reintentos acotados y auditoría transaccional en PostgreSQL 18. |
| **Cola de excepciones (`/review/`)** | Revisión humana de `FAIL` y `ERROR` conservando el resultado original de máquina, evidencia visual, puntaje y disposición auditada. |
| **Portable Windows x64 (ES / EN)** | Paquete `VisionLine-Portable-Windows-x64.zip` con CPython 3.14.11 embebido y lanzador nativo de bandeja (`VisionLine.exe` + WebView2). |

---

## Arquitectura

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

Consulta los contratos de API en [ARCHITECTURE.md](ARCHITECTURE.md) *(en inglés)*, el mapa navegable offline en [docs/architecture-map.html](docs/architecture-map.html), la plataforma de planta en [docs/industrial-platform.md](docs/industrial-platform.md) *(en inglés)*, la evaluación en [docs/evaluation.md](docs/evaluation.md) *(en inglés)* y los datasets en [docs/datasets-manifest.md](docs/datasets-manifest.md) *(en inglés)*.

---

## Evaluación empírica (MVTec AD bottle)

Evaluación reproducible con verificación SHA-256 del archivo fuente sobre **83 imágenes oficiales** de MVTec AD *bottle* (CC BY-NC-SA 4.0; ver [docs/evaluation.md](docs/evaluation.md) *(en inglés)*):

| Métrica (modelo congelado en CPU) | Resultado |
| --- | ---: |
| **AUROC** | **0.9444** |
| **Anomalías detectadas (umbral calibrado)** | **47 / 63** |
| **Falsos positivos en normales** | **1 / 20** |
| **Latencia de inferencia p95 (CPU)** | **18.60 ms** |
| **Latencia API + BD p95** | **95.72 ms** |

---

## Uso rápido — Portable para Windows (sin instalación)

1. Descarga **`VisionLine-Portable-Windows-x64.zip`** y su archivo `.sha256` desde [GitHub Releases](https://github.com/alexanderlopezz26/Visionline-edge/releases/latest).
2. Extrae la carpeta completa y ejecuta **`VisionLine.exe`**.
3. Configura PostgreSQL 18 desde el asistente inicial (credenciales cifradas con DPAPI) y abre la estación (`/`) o el estudio de planta (`/plant/`).

---

## Inicio rápido para desarrollo (código fuente)

Requiere **CPython 3.15.2** (Windows x64) y **PostgreSQL 18**:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\ABRIR-VISIONLINE.cmd
```

Para ejecutar con **Docker Compose** (PostgreSQL 18 + web + worker) o en modo **SQLite zero-config** sin PostgreSQL:

```powershell
docker compose up --build
# O localmente con SQLite:
$env:VISIONLINE_DB_ENGINE = "sqlite"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

Para ejecutar el reloj de estación desacoplado del navegador o correr pruebas y benchmark:

```powershell
.\.venv\Scripts\python.exe manage.py runstation
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py benchmark artifacts/system-demo-report.json --samples 100 --warmup 10
```

---

## API REST (`/api/v1/`)

| Método | Ruta | Propósito |
| --- | --- | --- |
| `GET`, `POST` | `/api/v1/inspections/`, `/export/?format=csv\|jsonl` y `/inspections/{key}/` | Enviar inspección idempotente, exportar auditoría CSV/JSONL y consultar detalle |
| `GET` | `/api/v1/station/status/?include=inspections`, `/inputs/`, `/metrics/` | Estado combinado de estación + inspecciones, imágenes disponibles y métricas |
| `POST` | `/api/v1/station/commands/` | Iniciar/detener replay o cambiar escenario del controlador |
| `GET`, `POST` | `/api/v1/plant/profiles/`, `/recipes/`, `/overview/` | Gestión de plantas, estaciones y recetas |
| `POST` | `/api/v1/plant/recipes/{key}/zones/`, `/train/`, `/activate/`, `/rollback/` | Configurar ROIs, entrenar con puerta de validación, activar y revertir |
| `GET` | `/api/v1/plant/drift/` | Reporte de *drift* de luminancia, contraste y tasa de rechazo |

---

## CI, alcance y licencias

- **CI (`.github/workflows/ci.yml`)**: ejecuta **Ruff**, `pip check`, chequeos/migraciones de Django sobre **PostgreSQL 18**, Playwright Chromium E2E + `pytest` con cobertura (`pytest-cov`), y validación del paquete portable Windows x64. Ver [docs/ci-cd.md](docs/ci-cd.md) *(en inglés)*.
- **Alcance**: el detector en CPU asume iluminación estable y piezas alineadas; todas las salidas de controlador son simuladas localmente en `127.0.0.1` (*dry-run* seguro).
- **Despliegue web / Docker con HTTPS**: detrás de un proxy TLS (Hugging Face Spaces, Render, AWS ALB o Nginx), configura `VISIONLINE_DEPLOYMENT_MODE=web`, `VISIONLINE_HTTPS_ONLY=1`, `VISIONLINE_ALLOWED_HOSTS=<tu-dominio>` y `DATABASE_URL=postgresql://...` (soporta `${PORT:-8000}`, subida directa de imágenes `POST /api/v1/inspections/upload/`, filtros/paginación, `manage.py seed_demo`, Bandit SAST en CI y `.github/workflows/deploy-web.yml`; mantiene `local` y `0` por defecto en el portable).

Consulta [CHANGELOG.md](CHANGELOG.md) *(en inglés)* y [SECURITY.md](SECURITY.md) *(en inglés)*. Licencia [MIT](LICENSE).
