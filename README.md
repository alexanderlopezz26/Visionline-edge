# VisionLine Edge QA

VisionLine runs a simulated visual inspection station on Windows. A CPU anomaly detector learns the appearance of normal parts. The operator replays images through a Django API, reviews individual decisions, and follows each delivery to an in-process controller. PostgreSQL stores the inspection, image fingerprint, model version and communication history.

## Run from a clean copy

Use Python 3.15.2, the PostgreSQL 18 binaries, and PowerShell. Run from the repository root. A clean copy can create a dedicated PostgreSQL cluster on loopback. The script creates the `visionline` login, the `visionline` and `test_visionline` databases, and an ignored `.env` for local credentials.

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

## Keep a replay running without the browser

Apply migrations first. With the station server running, use this command in a second PowerShell terminal at the repository root.

```powershell
.\.venv\Scripts\python.exe manage.py runstation
```

Use the same database, model and replay directory settings in both terminals. When the station displays **Process clock**, start a replay, close the browser tab, and reopen the station to see the saved progress. The process also handles pending controller retries. Press **Ctrl+C** to stop the process. After its last tick ages out, an open station tab shows **Browser clock** and drives replay as before. Without either clock, progress waits in PostgreSQL. Restarting the command resumes it and expires old delivery deadlines.

## Trace a replay run

Run `& $python manage.py migrate` after updating an existing checkout. Start and stop one synthetic replay, then start another and let it finish. Open **Replay history (new tab)** in the station to compare the two runs. The detail page shows the planned filenames and processed count, the result and delivery totals, and links from failed or errored inspections to their review.

Run history begins with replays started after this migration. Earlier and standalone inspections remain available through the original inspection API and exception queue.

## Review inspection exceptions

When upgrading from v0.1.0, run `manage.py migrate` using the project virtual environment. The new queue includes earlier FAIL and ERROR inspections.

1. Run the synthetic replay and open **Review exceptions (new tab)**. Filter the queue by station decision or review state.
2. Open a FAIL and compare its saved preview, score, threshold, model reference, and delivery with the evidence available to the reviewer.
3. Record a disposition, reviewer name or initials, and a short rationale. Find the entry under **Reviewed**. The page preserves the original machine result and the recorded human disposition.

The disposition documents a single investigation on the local workstation. Reviewer names are self-reported. Machine decisions and model evaluation continue to use the frozen baseline and its original results.

## Tests and benchmark

```powershell
& $python -m pytest --reuse-db
$env:VISIONLINE_BROWSER = '1'
& $python -m pytest --reuse-db
& $python manage.py benchmark artifacts/system-demo-report.json --samples 100 --warmup 10
```

The browser test uses an installed Microsoft Edge. The benchmark writes inspection and delivery rows to the station database. Finish active deliveries, close the operator page, and stop `runstation` before running it. Allow two seconds for the process heartbeat to expire. Use a new report path on subsequent runs. The in-process Django client measures request and database latency and simulator response.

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
