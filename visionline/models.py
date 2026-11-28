import uuid

from django.db import models
from django.db.models import Q


class Station(models.Model):
    state = models.CharField(max_length=12, default="idle")
    mode = models.CharField(max_length=16, default="normal")
    run_id = models.UUIDField(null=True)
    position = models.PositiveIntegerField(default=0)
    files = models.JSONField(default=list)


class Inspection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    part_id = models.CharField(max_length=100)
    image_reference = models.CharField(max_length=160)
    image_sha256 = models.CharField(max_length=64, blank=True)
    preview = models.BinaryField(null=True)
    model_version = models.CharField(max_length=64, blank=True)
    protocol = models.CharField(max_length=100)
    threshold = models.FloatField(null=True)
    score = models.FloatField(null=True)
    decision = models.CharField(max_length=5)
    error = models.CharField(max_length=32, blank=True)
    inference_ms = models.FloatField(null=True)
    latency_ms = models.FloatField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=(Q(decision="ERROR", score__isnull=True) |
                           Q(decision__in=["PASS", "FAIL"], score__isnull=False, threshold__isnull=False)),
                name="inspection_decision_score",
            )
        ]


class Delivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.OneToOneField(Inspection, on_delete=models.CASCADE, related_name="delivery")
    status = models.CharField(max_length=16, default="pending", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    duplicate_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    next_attempt = models.DateTimeField()
    applied_at = models.DateTimeField(null=True)
    acknowledged_at = models.DateTimeField(null=True)
    error = models.CharField(max_length=32, blank=True)
    events = models.JSONField(default=list)
