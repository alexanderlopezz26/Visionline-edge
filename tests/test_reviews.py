import re
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connections
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from visionline.models import Delivery, Inspection


def record(decision, part="B-019"):
    output = {"score": 2.5 if decision == "FAIL" else 1.5, "threshold": 2.0}
    if decision == "ERROR":
        output = {"error": "invalid_image"}
    inspection = Inspection.objects.create(part_id=part, decision=decision, **output)
    now = timezone.now()
    Delivery.objects.create(inspection=inspection, expires_at=now, next_attempt=now)
    return inspection


def url(inspection):
    return reverse("review-detail", args=[inspection.id])


def review_data(disposition="false_reject", note="Compared with the reference part."):
    return {"reviewer": "Quality desk", "disposition": disposition, "note": note}


@pytest.mark.django_db
def test_queue_filters_and_pages_preexisting_exceptions(client, monkeypatch):
    monkeypatch.setattr("visionline.reviews.PAGE_SIZE", 2)
    old = record("FAIL", "old")
    middle = record("ERROR", "middle")
    latest = record("FAIL", "latest")
    record("PASS", "good")
    # Equal timestamps are ordered by UUID to keep page boundaries stable.
    Inspection.objects.filter(pk__in=[old.pk, middle.pk, latest.pk]).update(created_at=timezone.now())
    expected = sorted([old, middle, latest], key=lambda item: item.pk, reverse=True)
    queue = reverse("review-queue")
    first = client.get(queue)
    assert list(first.context["inspections"]) == expected[:2]
    second = client.get(queue, {"before": first.context["next_before"]})
    assert list(second.context["inspections"]) == expected[2:]
    newest = re.search(r'href="([^"]+)">Newest', second.content.decode())
    assert client.get(newest[1]).context["inspections"] == expected[:2]
    assert not second.context["next_before"]
    assert client.get(queue, {"decision": "ERROR"}).context["inspections"] == [middle]
    assert client.get(queue, {"before": "invalid"}).status_code == 400
    assert client.get(queue, {"before": uuid.uuid4()}).status_code == 404


@pytest.mark.django_db
def test_review_preserves_inspection_and_delivery_and_is_idempotent(client):
    failure = record("FAIL")
    delivery = failure.delivery
    first = client.post(url(failure), review_data())
    assert first.status_code == 303
    assert client.post(url(failure), review_data()).status_code == 303
    detail = client.get(first["Location"])
    review = detail.context["inspection"].review
    assert review.reviewer == "Quality desk"
    assert review.created_at is not None
    assert review.disposition == "false_reject"
    assert client.post(url(failure), review_data("confirmed_defect")).status_code == 409
    assert failure.review.note == "Compared with the reference part."
    failure.refresh_from_db()
    delivery.refresh_from_db()
    assert (failure.decision, failure.score, delivery.status, delivery.attempts) == ("FAIL", 2.5, "pending", 0)
    queue = reverse("review-queue")
    assert client.get(queue).context["inspections"] == []
    assert client.get(queue, {"state": "reviewed"}).context["inspections"] == [failure]


@pytest.mark.django_db
def test_error_cannot_be_disposed_as_a_false_reject(client):
    errored, passed = record("ERROR"), record("PASS")
    assert client.post(url(errored), review_data()).status_code == 400
    assert client.post(url(errored), review_data("technical_issue", " ")).status_code == 400
    assert client.post(url(errored), review_data("technical_issue", "Checked input\x00")).status_code == 400
    assert client.post(url(passed), review_data()).status_code == 404
    assert client.post(url(errored), review_data("technical_issue")).status_code == 303
    assert client.get(url(errored)).context["inspection"].error == "invalid_image"


@pytest.mark.django_db
def test_review_post_uses_station_security_boundary(client):
    failure = record("FAIL")
    assert Client(enforce_csrf_checks=True).post(url(failure), review_data()).status_code == 403
    assert client.get(url(failure), REMOTE_ADDR="192.0.2.1").status_code == 403


@pytest.mark.django_db(transaction=True)
def test_simultaneous_reviews_store_one_audit_record():
    failure = record("FAIL")

    def submit(disposition):
        try:
            return Client().post(url(failure), review_data(disposition)).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(submit, ["confirmed_defect", "false_reject"]))
    assert sorted(statuses) == [303, 409]
    assert failure.review.disposition in {"confirmed_defect", "false_reject"}
