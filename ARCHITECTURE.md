# Architecture

VisionLine is a single-station Django application backed by PostgreSQL. The station browser calls the same replay API that an integration client uses. The foreground `runstation` command can drive replay and pending deliveries while the browser is closed. An open station page supplies the fallback clock. The UI is a loopback-only simulator for a trusted workstation.

## Vision and data

1. The replay source snapshots up to 500 sorted image names from one configured directory. It opens regular PNG/JPEG inputs with an 8 MiB compressed-size and four-megapixel limit. A failed capture creates an ERROR with no preview. A controlled 640-pixel preview and source SHA-256 are persisted for traceability.
2. The detector computes RGB channel means and standard deviations in corresponding 8×8 patches of a 128×128 image. Training normals estimate the center and scale for each patch descriptor. The score is the root mean square of the four largest squared patch distances. The scale floor controls noise amplification. The detector assumes aligned parts and stable lighting.
3. The command-line pipeline freezes detector parameters, threshold, preprocessing ID, seed, and split SHA-256 manifests into JSON. Runtime validates shape and finite numbers. The JSON hash identifies the exact model. The decision is FAIL at or above the threshold, PASS below it, and ERROR for invalid input or inference failure.

## Inspection and controller contract

- `GET /api/v1/station/inputs/` lists up to 500 sorted PNG/JPEG basenames from the configured replay directory. The HMI uses this catalog for individual inspections. A new submission rechecks eligibility and creates a standalone inspection and delivery through the existing API.
- `POST /api/v1/inspections/` accepts JSON with `id` (UUID idempotency key), `part_id`, and `image` (configured source basename). It returns 201 on creation, 200 for the same request, 409 when the UUID already names different data, and 400 for invalid input.
- `GET /api/v1/inspections/` returns the latest 30 rows. The detail endpoint `GET /api/v1/inspections/<id>/` includes attempt events. The nested `image/` endpoint returns the persisted PNG preview when available.
- `GET /api/v1/station/status/` reports replay state, position, scenario, lifetime counters and pending work. `POST /api/v1/station/commands/` accepts `start`, `stop`, `tick` or `mode` with a scenario. `GET /api/v1/metrics/` aggregates inspection and communication states.
- Start generates a run UUID. A run UUID and item index determine an inspection UUID. A row lock serializes station mutations. An inspection and its unique delivery record are created in one transaction. The simulator uses the delivery UUID as both idempotency key and ACK correlation ID.
- Each attempt records the inspection and message UUIDs, decision and whether it was applied. One delivery can apply a decision at most once. Three attempts, a 450 ms retry interval, and a four-second expiry bound retries. A delayed ACK becomes available after 650 ms from application. An ACK loss can leave a decision applied with a terminal timeout. Disconnection prevents application. Changing to Normal ACK allows a disconnected pending message to retry within its original window.
- Browser writes use Django CSRF. The documented server bind and application checks restrict requests to loopback. The app stores local previews and event history until the database is retired or managed by the operator.

The simulator persists receiver state beside delivery state and commits them together. A separate controller or multiple stations would require a different transport and execution model.

## Station clock

The station row lock arbitrates worker and browser ticks. Each accepted worker tick updates its heartbeat in the same transaction as the replay and delivery state. Worker ticks are spaced at least 500 ms apart and browser ticks return the current state while the heartbeat is younger than two seconds. After expiry, a browser can resume ticking. The same command can be restarted to resume progress and expire old delivery deadlines. Both terminals must share the station configuration and the same local PostgreSQL database.

## Replay run history

- `GET /replays/` lists persisted runs by start time. `GET /replays/<id>/` shows the planned filenames, processed count, inspection decisions and delivery outcomes. Both views paginate at 25 rows.
- Starting a run writes its UUID, timestamp and planned filenames within the station transaction. Each replay inspection references that run. A stop or completion records an end timestamp in the same transaction as the station transition.
- Planned filenames reflect the replay snapshot at start. Inspections record checksums for the inputs they actually read. The history distinguishes a stopped run from a complete run and counts its persisted results separately from deliveries.
- Run detail compares PASS, FAIL, ERROR and unprocessed counts against the planned input total. Unprocessed is planned minus persisted inspections. Controller delivery status and human review remain separate from these machine decision counts.
- The migration adds a nullable inspection link. Existing records and standalone API submissions remain visible through the original inspection routes. A replay that was already running during the upgrade continues under its original session.

## Exception review

- `GET /review/` lists unresolved FAIL and ERROR inspections by default. The operator can filter by station decision and review state. Each page contains up to 25 records, newest first by inspection timestamp and UUID. The cursor identifies the last record on the current page, so a new inspection ahead of that cursor leaves subsequent page boundaries stable.
- `GET /review/<id>/` shows the saved preview when available, inspection provenance, processing error, and controller delivery reference. The review opens in a new tab from the station.
- `POST /review/<id>/` accepts a CSRF-protected form with disposition, reviewer label, and rationale. FAIL can be recorded as confirmed defect, false reject, or inconclusive. ERROR can be recorded as technical issue or inconclusive. The label records self-reported attribution on the trusted workstation.
- The review is a separate one-to-one row linked to the inspection, with a server timestamp. An inspection row lock protects concurrent submissions. A first submission or identical retry redirects to the saved review. A conflicting final disposition returns 409 and displays the recorded review. The original result, score, and controller event remain the authoritative machine record.
