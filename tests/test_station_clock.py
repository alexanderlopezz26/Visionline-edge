from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.utils import timezone

from visionline.models import Delivery, Inspection, Station

COMMANDS = "/api/v1/station/commands/"
STATUS = "/api/v1/station/status/"


def post(client, action, **args):
    response = client.post(COMMANDS, {"action": action, **args}, content_type="application/json")
    assert response.status_code == 200
    return response.json()


@pytest.mark.django_db
def test_benchmark_requires_control_of_the_clock(tmp_path):
    call_command("runstation", "--once", stdout=StringIO())
    report = tmp_path / "report.json"
    with pytest.raises(CommandError, match="Stop runstation"):
        call_command("benchmark", report)
    assert not report.exists()


@pytest.mark.django_db(transaction=True)
def test_two_process_ticks_share_the_station_cadence(client, settings, tmp_path, monkeypatch):
    (tmp_path / "01.png").write_bytes(b"invalid capture fixture")
    (tmp_path / "02.png").write_bytes(b"another invalid capture fixture")
    settings.REPLAY_ROOT = tmp_path
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    post(client, "start")

    def pulse():
        try:
            call_command("runstation", "--once", stdout=StringIO())
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(pulse) for _ in range(2)]
        for future in futures:
            future.result()
    assert Station.objects.get().position == 1
    assert Inspection.objects.count() == Delivery.objects.count() == 1


@pytest.mark.django_db
def test_process_clock_resumes_and_browser_takes_over_if_it_stops(client, settings, tmp_path, monkeypatch):
    (tmp_path / "01.png").write_bytes(b"invalid capture fixture")
    (tmp_path / "02.png").write_bytes(b"another invalid capture fixture")
    settings.REPLAY_ROOT = tmp_path
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    assert post(client, "start")["position"] == 0
    assert client.get(STATUS).json()["position"] == 0
    assert Inspection.objects.count() == 0

    def pulse():
        call_command("runstation", "--once", stdout=StringIO())

    pulse()
    assert client.get(STATUS).json()["clock"] == "worker"
    assert post(client, "tick")["position"] == 1
    pulse()
    assert Station.objects.get().position == 1

    now += timedelta(seconds=3)
    assert client.get(STATUS).json()["clock"] == "browser"
    assert post(client, "tick")["state"] == "complete"
    assert Inspection.objects.count() == 2
    assert set(Inspection.objects.values_list("decision", flat=True)) == {"ERROR"}
    assert Delivery.objects.filter(status="acknowledged").count() == 2


@pytest.mark.django_db
def test_process_clock_drains_pending_deliveries_and_recovers_after_restart(client, settings, tmp_path, monkeypatch):
    (tmp_path / "01.png").write_bytes(b"invalid capture fixture")
    settings.REPLAY_ROOT = tmp_path
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    post(client, "mode", mode="timeout")
    post(client, "start")
    call_command("runstation", "--once", stdout=StringIO())
    row = Delivery.objects.get()
    assert (row.status, row.attempts) == ("pending", 1)
    now += timedelta(milliseconds=500)
    call_command("runstation", "--once", stdout=StringIO())
    row.refresh_from_db()
    assert (row.status, row.attempts) == ("pending", 2)

    # Restart after the delivery deadline. The original message expires without transmission.
    now += timedelta(seconds=5)
    call_command("runstation", "--once", stdout=StringIO())
    row.refresh_from_db()
    assert (row.status, row.attempts, row.duplicate_count) == ("timeout", 2, 1)
    assert Inspection.objects.count() == 1
    assert client.get(STATUS).json()["state"] == "complete"
