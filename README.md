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
| **Validación industrial multicondición (`manage.py run_validation`)** | Programa reproducible con separación estricta `train` / `calibration` / `validation` / `test`, bloqueo de fugas por SHA-256 + near-duplicate MAE/dHash, comparación cuantitativa `v1` vs `v2`, métricas industriales completas (AUROC, Precision, Recall, F1, FPR, FNR, FP/FN, P50/P95, throughput, disponibilidad) y separación explícita del benchmark académico MVTec AD (`CC BY-NC-SA 4.0`). |
| **Estudio de planta, cámaras y puesta en marcha (`/plant/`)** | Jerarquía `Planta → Área → Línea → Estación → Equipo → Cámara`, asistente guiado de puesta en marcha (sonda de conexión, captura de prueba con verificación óptica de nitidez/luminancia/contraste/recorte, parámetros ópticos y de iluminación), adaptadores extensibles (Replay, Static, USB UVC, RTSP, GigE Vision/GenICam) con trazabilidad honesta de hardware no comisionado, ROIs normalizados `[0..1]`, aprobación/despliegue con compuertas (`F1`/`Recall`/`FPR`/`FNR`), historial de despliegues, rollback y recomendaciones de reentrenamiento por deriva. |
| **Estudio de datasets y etiquetado (`/datasets/`)** | Colecciones versionadas por SKU con licencia y procedencia, carga PNG/JPEG sin EXIF, regiones de defectos normalizadas, detección de duplicados SHA-256 + dHash entre particiones, exportación ZIP reproducible con `manifest.json` y flujo de correcciones de operador con aprobación obligatoria de ingeniería (sin reentrenamiento automático). |
| **Centro de producción, calidad e integración OT (`/operations/`)** | Supervisión por turno (mañana/tarde/noche), rendimiento OK/NG, análisis Pareto SVG de defectos, detector de cambios de distribución (PSI), comparación por SKU y entre estaciones, métricas industriales por modelo activo, cliente/servidor loopback **OPC 40100-1 (OPC UA for Machine Vision)**, eventos **MQTT** con cola offline y recuperación, y auditoría de comandos siempre en `dry-run` por defecto. |
| **Estación HMI, historial y excepciones (`/`, `/replays/`, `/review/`)** | Mapa de calor `<canvas>` 16×16 con opacidad regulable, drawer `<dialog>` de detalle, carga directa PNG/JPEG, exportación CSV/JSONL, atajos (`Space`, `H`, `1`–`6`), simulador OT transaccional y cola humana de excepciones. |
| **Portable Windows x64 (ES / EN)** | Paquete `VisionLine-Portable-Windows-x64.zip` con CPython 3.14.11 embebido y lanzador nativo de bandeja (`VisionLine.exe` + WebView2). |

---

## Arquitectura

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

Consulta los contratos de API en [ARCHITECTURE.md](ARCHITECTURE.md) *(en inglés)*, el mapa navegable offline en [docs/architecture-map.html](docs/architecture-map.html), la plataforma de planta en [docs/industrial-platform.md](docs/industrial-platform.md) *(en inglés)*, el programa de validación industrial y matriz de hardware/protocolos en [docs/industrial-validation.md](docs/industrial-validation.md) *(en inglés)*, la evaluación académica en [docs/evaluation.md](docs/evaluation.md) *(en inglés)* y el registro de licencias de datasets en [docs/datasets-manifest.md](docs/datasets-manifest.md) *(en inglés)*.

---

## Evaluación empírica — Benchmark académico (MVTec AD bottle)

> **Aviso de alcance y licencia:** MVTec AD está publicado bajo **CC BY-NC-SA 4.0** (uso no comercial). Los siguientes resultados corresponden exclusivamente a un **benchmark académico reproducible** y no representan rendimiento industrial general ni habilitan distribución comercial del dataset. Para la validación multicondición con suite MIT y la matriz honesta de cámaras/protocolos validados, consulta [docs/industrial-validation.md](docs/industrial-validation.md) *(en inglés)*.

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
| `GET`, `POST` | `/api/v1/plant/devices/discover/`, `/profiles/{key}/probe/`, `/test-capture/` | Descubrimiento local de fuentes/cámaras UVC, sonda de conexión, captura de prueba con vista previa y diagnóstico óptico |
| `POST` | `/api/v1/plant/recipes/{key}/zones/`, `/train/`, `/activate/`, `/rollback/` | Configurar ROIs, entrenar con compuerta (`F1`/`Recall`/`FPR`/`FNR`), activar y revertir |
| `GET`, `POST` | `/api/v1/plant/models/{key}/approve/`, `/deploy/`, `/models/compare/` | Aprobar, desplegar y comparar versiones por receta, SKU y estación |
| `GET`, `POST` | `/api/v1/datasets/`, `/samples/`, `/import-directory/`, `/bump-version/`, `/export/`, `/corrections/` | Gestión de datasets, anotador visual de regiones, importación masiva, exportación ZIP y correcciones humanas aprobadas |
| `GET`, `POST` | `/api/v1/industrial/status/`, `/opcua/command/`, `/opcua/selftest/`, `/mqtt/publish/` | Estado, autoprueba de 11 pasos OPC 40100-1 (Machine Vision) y MQTT con cola offline en dry-run |
| `GET`, `POST` | `/api/v1/operations/summary/`, `/api/v1/validation/run/` y `/api/v1/plant/drift/` | Centro de producción y calidad (turnos, Pareto, tendencias, PSI, validación multicondición y deriva) |

---

## CI, alcance y licencias

- **CI (`.github/workflows/ci.yml`)**: ejecuta **Ruff**, `pip check`, chequeos/migraciones de Django sobre **PostgreSQL 18**, Playwright Chromium E2E + `pytest` con cobertura (`pytest-cov`), y validación del paquete portable Windows x64. Ver [docs/ci-cd.md](docs/ci-cd.md) *(en inglés)*.
- **Alcance**: el detector en CPU asume iluminación estable y piezas alineadas; todas las salidas de controlador son simuladas localmente en `127.0.0.1` (*dry-run* seguro).
- **Despliegue web / Docker con HTTPS**: detrás de un proxy TLS (Hugging Face Spaces, Render, AWS ALB o Nginx), configura `VISIONLINE_DEPLOYMENT_MODE=web`, `VISIONLINE_HTTPS_ONLY=1`, `VISIONLINE_ALLOWED_HOSTS=<tu-dominio>` y `DATABASE_URL=postgresql://...` (soporta `${PORT:-8000}`, subida directa de imágenes `POST /api/v1/inspections/upload/`, filtros/paginación, `manage.py seed_demo`, Bandit SAST en CI y `.github/workflows/deploy-web.yml`; mantiene `local` y `0` por defecto en el portable).

Consulta [CHANGELOG.md](CHANGELOG.md) *(en inglés)* y [SECURITY.md](SECURITY.md) *(en inglés)*. Licencia [MIT](LICENSE).
