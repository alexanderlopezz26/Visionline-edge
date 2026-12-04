# VisionLine Edge QA

VisionLine runs a simulated visual inspection station on Windows. A CPU anomaly detector learns the appearance of normal parts. The operator replays images through a Django API, reviews individual decisions, and follows each delivery to an in-process controller. PostgreSQL stores the inspection, image fingerprint, model version and communication history.

The project demonstrates normal-only model calibration, transactional inspection records, and ACK correlation across an IT/OT boundary represented by a local simulator. The [portfolio guide in Spanish](PORTFOLIO_GUIDE.md) walks through those decisions and includes interview questions and hands-on exercises.

## Run from a clean copy

Use Python 3.15.2, the PostgreSQL 18 binaries, and PowerShell. Run from the repository root. A clean copy can create a dedicated PostgreSQL cluster on loopback. The script creates the `visionline` login, the `visionline` and `test_visionline` databases, and an ignored `.env` for local credentials. If the Windows `py` launcher is unavailable, run the same `-m venv .venv` command with your installed Python 3.15.2 executable.

CPython 3.15.2 on Windows x64 is the verified setup. Django 6.1.3 and NumPy 2.5.5 set a declared minimum of Python 3.12. The pinned dependencies publish wheel tags for CPython 3.12 through 3.15 on Windows x64 and Linux x86-64 with compatible glibc. Runtime testing covers 3.15.2 on Windows. The included PostgreSQL provisioning script is Windows-specific. [Django support matrix](https://docs.djangoproject.com/en/6.1/releases/6.1/#python-compatibility) · [NumPy wheels](https://pypi.org/project/numpy/2.5.5/#files)

```powershell
py -3.15 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --only-binary=:all: -r requirements-dev.txt
.\scripts\local-db.ps1 Initialize
& $python manage.py migrate
& $python -m visionline.dataset demo data/demo
& $python -m visionline.dataset freeze data/demo artifacts/demo.json --kind synthetic
& $python manage.py runserver --insecure --noreload 127.0.0.1:8000
```

Open [the operator station](http://127.0.0.1:8000/) and select **Start replay**. The 25 generated inputs include normal parts, synthetic defects and one corrupted image. Run the server only on loopback. The `--insecure` development-server flag serves local CSS and JS with Django debug disabled. On subsequent sessions use `.\scripts\local-db.ps1 Start` if PostgreSQL is stopped. Use `Stop` when finished. Supply the same custom `-Port` on later starts if you changed it during initialization.

For an existing local PostgreSQL service, create a non-admin `visionline` login and give it ownership of two new databases named `visionline` and `test_visionline`. Set `VISIONLINE_DB_PORT`, `VISIONLINE_DB_PASSWORD` and `VISIONLINE_SECRET` as environment variables or in the ignored `.env`.

## Inspect one image

Open **Inspect one image**, choose a source image, enter its part ID and select **Inspect image**. With the synthetic demo and Normal ACK, try `000.png` and then the corrupt fixture `024.png`. The first produces a PASS and preview. The second records an ERROR with no score. **Open inspection record** opens the saved result, delivery status and attempt history for that submission. The station's top navigation keeps replay history and exception review in the same tab. Individual inspections also appear in recent history and lifetime counts.

If the response is interrupted, leave the tab open and retry with the same part ID and image. The station reuses the request UUID and retrieves the existing record if the first submission reached the database. After a confirmed result, another submission starts a new inspection. Close and reopen the panel to refresh the source filenames if the directory changes.

## Keep a replay running without the browser

Apply migrations first. With the station server running, use this command in a second PowerShell terminal at the repository root.

```powershell
.\.venv\Scripts\python.exe manage.py runstation
```

Use the same database, model and replay directory settings in both terminals. When the station displays **Process clock**, start a replay, close the browser tab, and reopen the station to see the saved progress. The process also handles pending controller retries. Press **Ctrl+C** to stop the process. After its last tick ages out, an open station tab shows **Browser clock** and drives replay as before. Without either clock, progress waits in PostgreSQL. Restarting the command resumes it and expires old delivery deadlines.

## Trace a replay run

Run `& $python manage.py migrate` after updating an existing checkout. Start and stop one synthetic replay, then start another and let it finish. Open **Replay history** from the station's top navigation to compare the two runs. The detail page shows the planned filenames and processed count, the result and delivery totals, and links from failed or errored inspections to their review.

Each outcome bar uses the full planned lot as its denominator. An image with a processing error counts under ERROR. Images still waiting or left over when a run stops count under Unprocessed. Run history begins with replays started after the history migration. Earlier and standalone inspections remain available through the original inspection API and exception queue.

Open the [offline architecture map](docs/architecture-map.html) from a local copy for a clickable source walkthrough.

## Review inspection exceptions

When upgrading from v0.1.0, run `manage.py migrate` using the project virtual environment. The new queue includes earlier FAIL and ERROR inspections.

1. Run the synthetic replay and open **Exception review** from the station's top navigation. Filter the queue by station decision or review state.
2. Open a FAIL and compare its saved preview, score, threshold, model reference, and delivery with the evidence available to the reviewer.
3. Record a disposition, reviewer name or initials, and a short rationale. Find the entry under **Reviewed**. The page preserves the original machine result and the recorded human disposition.

The disposition documents a single investigation on the local workstation. Reviewer names are self-reported. Machine decisions and model evaluation continue to use the frozen baseline and its original results.

## Continuous integration and release process

GitHub Actions runs the reproducible quality gate on pull requests targeting `main` and on pushes to `main`. The workflow provisions a disposable PostgreSQL 18 service, installs the pinned development requirements, checks dependency consistency and Django configuration, validates migrations, compiles the project, installs Playwright-managed Chromium, and runs the complete test suite including browser journeys.

CI uses synthetic fixtures only. It does not download MVTec AD, train a model, access a developer database, or use production credentials. The browser runner uses bundled Chromium in CI; local browser acceptance defaults to Microsoft Edge.

See [CI/CD and source releases](docs/ci-cd.md) for the workflow, security boundaries, and manual release process. Continuous deployment is intentionally disabled: this product is a loopback-only workstation with local PostgreSQL, model artifacts, and operator-selected image inputs, not an approved public or hosted service.

## Tests and benchmark

```powershell
& $python -m pytest --reuse-db
$env:VISIONLINE_BROWSER = '1'
& $python -m pytest --reuse-db
& $python manage.py benchmark artifacts/system-demo-report.json --samples 100 --warmup 10
```

The browser test uses an installed Microsoft Edge. The benchmark writes inspection and delivery rows to the station database. Finish active deliveries, close the operator page, and stop `runstation` before running it. Allow two seconds for the process heartbeat to expire. Use a new report path on subsequent runs. The in-process Django client measures request and database latency and simulator response.

## Compare patch scales on synthetic captures

To compare the deployed score with an experimental two-scale score on held-out synthetic captures, run `& $python -m visionline.experiment artifacts/patch-study.json` with a new output path. See the [experiment protocol](docs/evaluation.md#synthetic-patch-scale-experiment).

For an independent dataset, use the [local capture workflow](docs/independent-captures.md) to label images by group, freeze the RGB and local-contrast recipes, then evaluate both on the same held-out captures.

## MVTec AD bottle

Obtain the 148 MB bottle archive from the [MVTec AD publisher](https://www.mvtec.com/research-teaching/datasets/mvtec-ad/downloads). Use the included publisher terms and attribution under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Keep images, trained artifacts and per-image reports local. The synthetic demo runs independently of MVTec.

```powershell
tar -xf data/bottle.tar.xz -C data
& $python -m visionline.dataset freeze data/bottle artifacts/bottle-v1.json --kind mvtec-bottle --archive data/bottle.tar.xz
& $python -m visionline.dataset evaluate data/bottle artifacts/bottle-v1.json artifacts/bottle-v1-report.json --archive data/bottle.tar.xz
```

Create `data` and place the archive there before extraction. The first command produces `data/bottle/train` and `data/bottle/test`. The freeze step only reads training normals and fingerprints the source archive. Evaluation checks the SHA-256 of the archive, the test groups and counts, and the bytes of the manifest entries against the archive. [Evaluation protocol and results](docs/evaluation.md)

The station accepts a flat directory of local images via `VISIONLINE_REPLAY_DIR` and a frozen artifact via `VISIONLINE_MODEL`. Use a model trained on the same part category under similar capture conditions. [Station and API contracts](ARCHITECTURE.md)

The frozen model scored 0.9444 AUROC on 83 official images. At its calibrated threshold it detected 47 of 63 anomalies and flagged one of 20 normals. The bottle station benchmark reported 18.60 ms inference p95 and 95.72 ms API p95. [Full results and conditions](docs/evaluation.md)

## Three-minute demo

| Time | Action |
| --- | --- |
| 0:00–0:45 | Start the synthetic lot. Show the image, score, threshold, PASS/FAIL, and the inspection UUID. |
| 0:45–1:25 | Stop the replay, choose Disconnected, and start again. Show the pending delivery, switch to Normal ACK within the retry window, and open the inspection detail API to show the same message UUID and attempt events. |
| 1:25–2:05 | Let a normal replay reach the corrupted fixture. Show ERROR with no score or image and the acknowledgement of that ERROR decision. |
| 2:05–3:00 | Explain the normal-only training and calibration split, the official confusion matrix, and how held-out false negatives differ from processing errors. |

The detector assumes stable lighting and aligned parts. This CPU baseline reports image-level scores. The UI, foreground clock, PostgreSQL and controller simulator run on one workstation. All controller outputs remain simulated. Simulator timeouts measure application-level delivery behavior.

## Portfolio notes

- Built a local visual inspection station with Django and PostgreSQL, recording source checksums, model versions, decisions and controller events.
- Implemented a normal-only CPU detector with a frozen threshold and a checksum-verified MVTec AD evaluation pipeline.
- Verified browser replay and tested fail-closed inference, ACK correlation, bounded retries, deduplication and reconnection.

**Interview prompt (ES).** Explica qué aprende el baseline de las normales, cómo separaste calibración y test, y qué significa un timeout con una decisión ya aplicada.

**Interview prompt (EN).** Explain why the threshold was frozen before testing, how you would investigate missed defects, and how the simulator applies each decision at most once.
