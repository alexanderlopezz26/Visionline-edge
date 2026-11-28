# Architecture

VisionLine is a single-station Django application backed by PostgreSQL. The browser calls the same API that an integration client uses. A local operator page drives the replay clock every 500 ms while the station runs or has pending deliveries. Closing all operator pages pauses replay and retry processing. A subsequent poll expires overdue messages and resumes a running replay. The UI is a loopback-only simulator for a single trusted workstation and operator.

## Vision and data

1. The replay source snapshots up to 500 sorted image names from one configured directory. It opens regular PNG/JPEG inputs with an 8 MiB compressed-size and four-megapixel limit. A failed capture creates an ERROR with no preview. A controlled 640-pixel preview and source SHA-256 are persisted for traceability.
2. The detector computes RGB channel means and standard deviations in corresponding 8×8 patches of a 128×128 image. Training normals estimate the center and scale for each patch descriptor. The score is the root mean square of the four largest squared patch distances. The scale floor controls noise amplification. The detector assumes aligned parts and stable lighting.
3. The command-line pipeline freezes detector parameters, threshold, preprocessing ID, seed, and split SHA-256 manifests into JSON. Runtime validates shape and finite numbers. The JSON hash identifies the exact model. The decision is FAIL at or above the threshold, PASS below it, and ERROR for invalid input or inference failure.

## Inspection and controller contract

- `POST /api/v1/inspections/` accepts JSON with `id` (UUID idempotency key), `part_id`, and `image` (configured source basename). It returns 201 on creation, 200 for the same request, 409 when the UUID already names different data, and 400 for invalid input.
- `GET /api/v1/inspections/` returns the latest 30 rows. The detail endpoint `GET /api/v1/inspections/<id>/` includes attempt events. The nested `image/` endpoint returns the persisted PNG preview when available.
- `GET /api/v1/station/status/` reports replay state, position, scenario, lifetime counters and pending work. `POST /api/v1/station/commands/` accepts `start`, `stop`, `tick` or `mode` with a scenario. `GET /api/v1/metrics/` aggregates inspection and communication states.
- Start generates a run UUID. A run UUID and item index determine an inspection UUID. A row lock serializes station mutations. An inspection and its unique delivery record are created in one transaction. The simulator uses the delivery UUID as both idempotency key and ACK correlation ID.
- Each attempt records the inspection and message UUIDs, decision and whether it was applied. One delivery can apply a decision at most once. Three attempts, a 450 ms retry interval, and a four-second expiry bound retries. A delayed ACK becomes available after 650 ms from application. An ACK loss can leave a decision applied with a terminal timeout. Disconnection prevents application. Changing to Normal ACK allows a disconnected pending message to retry within its original window.
- Browser writes use Django CSRF. The documented server bind and application checks restrict requests to loopback. The app stores local previews and event history until the database is retired or managed by the operator. The local architecture assumes one driver of the replay clock during normal operation.

The simulator persists receiver state beside delivery state and commits them together. A separate controller, multiple stations or autonomous scheduling would require a different transport and execution model.
