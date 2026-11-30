import uuid

import pytest
from django.urls import reverse

from visionline.dataset import freeze, make_demo
from visionline.models import Inspection, ReplayRun, Station


@pytest.mark.django_db
def test_replay_history_keeps_stopped_and_completed_runs_separate(client, settings, tmp_path):
    root = tmp_path / "demo"
    make_demo(root)
    model = tmp_path / "model.json"
    freeze(root, "synthetic", model)
    settings.MODEL_PATH = model
    settings.REPLAY_ROOT = root / "replay"
    for source in settings.REPLAY_ROOT.iterdir():
        if source.name not in {"000.png", "001.png", "024.png"}:
            source.unlink()

    def command(action):
        response = client.post("/api/v1/station/commands/", {"action": action}, content_type="application/json")
        assert response.status_code == 200
        return response.json()

    stopped = command("start")["run_id"]
    command("tick")
    command("stop")
    standalone = uuid.uuid4()
    assert client.post("/api/v1/inspections/", {
        "id": str(standalone), "part_id": "bench-piece", "image": "000.png",
    }, content_type="application/json").status_code == 201
    assert Inspection.objects.get(pk=standalone).replay_run_id is None
    complete = command("start")["run_id"]
    for _ in range(3):
        command("tick")

    history = client.get(reverse("replay-list"))
    assert [run.pk for run in history.context["page_obj"]] == [
        uuid.UUID(complete), uuid.UUID(stopped),
    ]
    partial = client.get(reverse("replay-detail", args=[stopped]))
    assert partial.context["run"].state == "stopped"
    assert partial.context["run"].ended_at is not None
    assert partial.context["processed"] == 1
    assert partial.context["outcomes"] == {"PASS": 1, "FAIL": 0, "ERROR": 0, "Unprocessed": 2}
    assert partial.context["run"].inputs == ["000.png", "001.png", "024.png"]
    report = client.get(reverse("replay-detail", args=[complete]))
    assert report.context["run"].state == "complete"
    assert report.context["processed"] == 3
    assert report.context["outcomes"] == {"PASS": 1, "FAIL": 1, "ERROR": 1, "Unprocessed": 0}
    assert report.context["deliveries"]["acknowledged"] == 3
    assert report.context["run"].inspections.count() == 3
    assert client.get(reverse("replay-detail", args=[uuid.uuid4()])).status_code == 404


@pytest.mark.django_db
def test_replay_history_preserves_legacy_active_run(client, settings, tmp_path):
    settings.REPLAY_ROOT = tmp_path
    run_id = uuid.uuid4()
    Station.objects.create(pk=1, state="running", run_id=run_id, files=["missing.png"])
    response = client.post("/api/v1/station/commands/", {"action": "tick"}, content_type="application/json")
    assert response.json()["state"] == "complete"
    assert Inspection.objects.get(pk=uuid.uuid5(run_id, "0")).replay_run_id is None
    assert ReplayRun.objects.count() == 0
