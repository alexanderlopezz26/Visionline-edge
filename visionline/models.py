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


class PlantProfile(models.Model):
    class SourceType(models.TextChoices):
        DIRECTORY_REPLAY = "directory_replay", "Directory replay (recorded images)"
        STATIC_IMAGE = "static_image", "Static image file"
        VIDEO_FILE = "video_file", "Recorded video file"
        USB_CAMERA = "usb_camera", "USB camera (UVC)"
        RTSP_STREAM = "rtsp_stream", "RTSP camera stream"
        GIGE_VISION = "gige_vision", "GigE Vision industrial camera"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plant_name = models.CharField(max_length=80)
    area_name = models.CharField(max_length=80, blank=True)
    line_name = models.CharField(max_length=80)
    station_name = models.CharField(max_length=80)
    equipment_name = models.CharField(max_length=80, blank=True)
    camera_name = models.CharField(max_length=80, default="Replay Camera")
    source_type = models.CharField(
        max_length=24, choices=SourceType, default=SourceType.DIRECTORY_REPLAY
    )
    source_uri = models.CharField(max_length=260, blank=True)
    camera_params = models.JSONField(default=dict)
    is_active = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_active", "plant_name", "line_name", "station_name")


class InspectionRecipe(models.Model):
    class InspectionType(models.TextChoices):
        ANOMALY = "anomaly", "Surface & anomaly detection"
        PRESENCE = "presence", "Presence / absence check"
        DEFECT_ZONE = "defect_zone", "Zonal defect inspection"

    class RiskProfile(models.TextChoices):
        HIGH_RECALL = "high_recall", "High recall (minimize missed defects)"
        BALANCED = "balanced", "Balanced (calibrated threshold)"
        LOW_FPR = "low_fpr", "Low false reject (minimize false alarms)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plant = models.ForeignKey(PlantProfile, on_delete=models.CASCADE, related_name="recipes")
    name = models.CharField(max_length=100)
    product_code = models.CharField(max_length=64)
    inspection_type = models.CharField(
        max_length=32, choices=InspectionType, default=InspectionType.ANOMALY
    )
    zones = models.JSONField(default=list)
    classes = models.JSONField(default=list)
    risk_profile = models.CharField(
        max_length=20, choices=RiskProfile, default=RiskProfile.BALANCED
    )
    threshold_override = models.FloatField(null=True, blank=True)
    plc_dry_run = models.BooleanField(default=True)
    output_config = models.JSONField(default=dict)
    is_active = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_active", "name", "-updated_at")


class ModelVersion(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        VALIDATED = "validated", "Validated"
        DEPLOYED = "deployed", "Deployed"
        ARCHIVED = "archived", "Archived"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipe = models.ForeignKey(
        InspectionRecipe, on_delete=models.CASCADE, related_name="model_versions"
    )
    version_tag = models.CharField(max_length=48)
    protocol = models.CharField(max_length=100)
    artifact_path = models.CharField(max_length=260)
    artifact_sha256 = models.CharField(max_length=64)
    dataset_manifest = models.JSONField(default=dict)
    training_config = models.JSONField(default=dict)
    metrics = models.JSONField(default=dict)
    validation_passed = models.BooleanField(default=False)
    validation_gate = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status, default=Status.DRAFT, db_index=True)
    parent_version = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="derived_versions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    deployed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")


class Inspection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    replay_run = models.ForeignKey(ReplayRun, null=True, on_delete=models.PROTECT, related_name="inspections")
    recipe = models.ForeignKey(
        InspectionRecipe, null=True, blank=True, on_delete=models.SET_NULL, related_name="inspections"
    )
    model_version_record = models.ForeignKey(
        ModelVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="inspections"
    )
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
    telemetry = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["-created_at", "-id"], condition=Q(decision__in=REVIEWABLE_DECISIONS),
                         name="inspection_review_queue_idx"),
            models.Index(fields=["decision"], name="inspection_decision_idx"),
            models.Index(fields=["recipe", "-created_at", "-id"], name="inspection_recipe_recent_idx"),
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
