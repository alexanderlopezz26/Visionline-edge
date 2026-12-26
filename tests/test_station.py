import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import Client
from django.utils import timezone

from visionline import controller
from visionline.dataset import freeze, make_demo
from visionline.models import Delivery, Inspection

API = "/api/v1/"
COMMANDS = API + "station/commands/"
INSPECTIONS = API + "inspections/"
pytestmark = pytest.mark.django_db


@pytest.fixture
def replay(tmp_path, settings):
    root = tmp_path / "demo"
    make_demo(root)
    model = tmp_path / "model.json"
    freeze(root, "synthetic", model)
    settings.MODEL_PATH = model
    settings.REPLAY_ROOT = root / "replay"
    return root


def submit(client, image="000.png", key=None):
    return client.post(INSPECTIONS, {"id": str(key or uuid.uuid4()), "part_id": "unit-1", "image": image},
                       content_type="application/json")


def command(client, action, mode=None):
    response = client.post(COMMANDS, {"action": action, "mode": mode}, content_type="application/json")
    assert response.status_code == 200, response.content
    return response.json()


def test_postgres_and_integrity():
    assert connection.vendor == "postgresql"
    assert connection.settings_dict["NAME"] == "test_visionline"
    with pytest.raises(IntegrityError), transaction.atomic():
        Inspection.objects.create(decision="PASS")


def test_input_catalog_matches_standalone_submission(client, settings, tmp_path):
    settings.REPLAY_ROOT = tmp_path
    endpoint = API + "station/inputs/"
    assert client.get(endpoint).json() == {"items": []}
    for name in ("b.JPG", "a.png", "notes.txt"):
        (tmp_path / name).touch()
    (tmp_path / "folder.png").mkdir()
    assert client.get(endpoint).json() == {"items": ["a.png", "b.JPG"]}
    (tmp_path / "a.png").unlink()
    assert submit(client, image="a.png").status_code == 400
    assert not Inspection.objects.exists()
    assert client.post(endpoint).status_code == 405
    assert client.get(endpoint, REMOTE_ADDR="192.0.2.1").status_code == 403


def test_idempotency_and_image_trace(client, replay):
    key = uuid.uuid4()
    response = submit(client, key=key)
    assert response.status_code == 201
    row = response.json()
    assert row["image_sha256"] and row["model_version"]
    assert row["delivery"]["status"] == "acknowledged"
    assert client.get(row["image_url"])["Content-Type"] in {"image/webp", "image/png"}
    assert submit(client, key=key).status_code == 200
    assert submit(client, key=key, image="001.png").status_code == 409
    assert Inspection.objects.count() == Delivery.objects.count() == 1


def test_input_guards_and_csrf(client, replay):
    assert submit(client, image="../train/good/001.png").status_code == 400
    assert submit(Client(enforce_csrf_checks=True)).status_code == 403
    assert client.get(INSPECTIONS, REMOTE_ADDR="192.0.2.1").status_code == 403
    assert client.get(COMMANDS).status_code == 405


def test_invalid_and_missing_model_fail_closed(client, replay, settings):
    invalid = submit(client, image="024.png").json()
    assert (invalid["decision"], invalid["score"], invalid["error"]) == ("ERROR", None, "invalid_image")
    assert invalid["image_url"] is None
    settings.MODEL_PATH = replay / "missing.json"
    failed = submit(client).json()
    assert (failed["decision"], failed["score"], failed["error"]) == ("ERROR", None, "inference_failed")
    assert failed["delivery"]["status"] == "acknowledged"


@pytest.mark.parametrize("mode, expected, attempts, duplicates", [
    ("normal", "acknowledged", 1, 0),
    ("delayed", "acknowledged", 2, 1),
    ("timeout", "timeout", 3, 2),
    ("disconnected", "failed", 3, 0),
    ("duplicate", "acknowledged", 1, 1),
])
def test_scenarios(mode, expected, attempts, duplicates):
    now = timezone.now()
    row = Inspection.objects.create(decision="ERROR")
    delivery = Delivery.objects.create(inspection=row, expires_at=now + controller.TTL, next_attempt=now)
    for tick in range(4):
        controller.advance(delivery, mode, now + tick * controller.RETRY_DELAY)
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts, delivery.duplicate_count) == (expected, attempts, duplicates)
    assert (delivery.acknowledged_at is not None) == (expected == "acknowledged")
    assert (delivery.applied_at is None) == (mode == "disconnected")
    transmitted = [event for event in delivery.events if "attempt" in event]
    assert {event["decision"] for event in transmitted} == {"ERROR"}
    assert {event["message_id"] for event in transmitted} == {str(delivery.id)}
    assert sum(event["applied"] for event in transmitted) == (mode != "disconnected")


def test_reconnect_and_ack_correlation(client, replay):
    command(client, "mode", "disconnected")
    row = submit(client).json()
    delivery = Delivery.objects.get(pk=row["delivery"]["id"])
    assert not controller.acknowledge(delivery, controller.Ack(uuid.uuid4()), timezone.now())
    assert delivery.status == "pending"
    assert delivery.applied_at is None
    Delivery.objects.filter(pk=delivery.pk).update(next_attempt=timezone.now() - timedelta(seconds=1))
    command(client, "mode", "normal")
    command(client, "tick")
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts, delivery.duplicate_count) == ("acknowledged", 2, 0)


def test_expiry_blocks_late_delivery(client, replay):
    command(client, "mode", "disconnected")
    row = submit(client).json()
    Delivery.objects.filter(pk=row["delivery"]["id"]).update(expires_at=timezone.now() - timedelta(seconds=1))
    command(client, "mode", "normal")
    command(client, "tick")
    delivery = Delivery.objects.get(pk=row["delivery"]["id"])
    assert delivery.status == "failed"
    assert delivery.applied_at is None


def test_replay_order_stop_and_completion(client, replay):
    state = command(client, "start")
    assert state["total"] == 25
    assert command(client, "tick")["position"] == 1
    assert command(client, "stop")["state"] == "stopped"
    assert command(client, "tick")["position"] == 1
    assert command(client, "start")["position"] == 0
    for _ in range(25):
        state = command(client, "tick")
    assert state["state"] == "complete"
    assert state["counts"]["ERROR"] == 1
    rows = Inspection.objects.exclude(part_id="unit-1").order_by("created_at")
    assert list(rows.values_list("image_reference", flat=True))[1:] == [f"{i:03}.png" for i in range(25)]


@pytest.mark.django_db(transaction=True)
def test_concurrent_api_retry_creates_one_inspection(replay):
    key = uuid.uuid4()

    def request():
        close_old_connections()
        try:
            return submit(Client(), key=key).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: request(), range(2)))
    assert sorted(statuses) == [200, 201]
    assert Inspection.objects.count() == Delivery.objects.count() == 1
