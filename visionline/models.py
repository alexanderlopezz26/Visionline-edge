import uuid

from django.db import models
from django.db.models import Q

REVIEWABLE_DECISIONS = ("FAIL", "ERROR")


class Station(models.Model):
    state = models.CharField(max_length=12, default="idle")
    mode = models.CharField(max_length=16, default="normal")
    run_id = models.UUIDField(null=True)
    position = models.PositiveIntegerField(default=0)
    files = models.JSONField(default=list)
    worker_tick_at = models.DateTimeField(null=True)


class ReplayRun(models.Model):
    class State(models.TextChoices):
        RUNNING = "running", "Running"
        STOPPED = "stopped", "Stopped"
        COMPLETE = "complete", "Complete"

    id = models.UUIDField(primary_key=True, editable=False)
    state = models.CharField(max_length=12, choices=State, default=State.RUNNING)
    inputs = models.JSONField()
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    ended_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ("-started_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=(Q(state="running", ended_at__isnull=True)
                           | Q(state__in=["complete", "stopped"], ended_at__isnull=False)),
                name="replay_run_state_matches_end",
            )
        ]


class Inspection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    replay_run = models.ForeignKey(ReplayRun, null=True, on_delete=models.PROTECT, related_name="inspections")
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
        indexes = [
            models.Index(fields=["-created_at", "-id"], condition=Q(decision__in=REVIEWABLE_DECISIONS),
                         name="inspection_review_queue_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(Q(decision="ERROR", score__isnull=True) |
                           Q(decision__in=["PASS", "FAIL"], score__isnull=False, threshold__isnull=False)),
                name="inspection_decision_score",
            )
        ]


class InspectionReview(models.Model):
    class Disposition(models.TextChoices):
        CONFIRMED_DEFECT = "confirmed_defect", "Confirmed defect"
        FALSE_REJECT = "false_reject", "False reject"
        TECHNICAL_ISSUE = "technical_issue", "Technical issue"
        INCONCLUSIVE = "inconclusive", "Inconclusive"

    inspection = models.OneToOneField(Inspection, on_delete=models.PROTECT, related_name="review")
    disposition = models.CharField(max_length=16, choices=Disposition)
    reviewer = models.CharField(max_length=60)
    note = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)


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
