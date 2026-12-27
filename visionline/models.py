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
    commissioning_state = models.JSONField(default=dict)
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
        APPROVED = "approved", "Approved"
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
    approved_by = models.CharField(max_length=60, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.CharField(max_length=300, blank=True)
    parent_version = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="derived_versions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    deployed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")


class ModelDeploymentEvent(models.Model):
    class Action(models.TextChoices):
        APPROVED = "approved", "Approved"
        DEPLOYED = "deployed", "Deployed"
        ROLLED_BACK = "rolled_back", "Rolled back"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipe = models.ForeignKey(
        InspectionRecipe, on_delete=models.CASCADE, related_name="deployment_events"
    )
    model_version = models.ForeignKey(
        ModelVersion, on_delete=models.CASCADE, related_name="deployment_events"
    )
    previous_version = models.ForeignKey(
        ModelVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="superseded_events"
    )
    action = models.CharField(max_length=20, choices=Action)
    actor = models.CharField(max_length=60, default="system")
    reason = models.CharField(max_length=300, blank=True)
    station_name = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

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


class DatasetCollection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    product_code = models.CharField(max_length=64, db_index=True)
    version_tag = models.CharField(max_length=48, default="v1.0")
    license_name = models.CharField(max_length=80, default="Internal / Authorized Plant Data")
    commercial_allowed = models.BooleanField(default=True)
    categories = models.JSONField(default=list)
    provenance = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "name")


class DatasetSample(models.Model):
    class Split(models.TextChoices):
        TRAIN = "train", "Train"
        CALIBRATION = "calibration", "Calibration"
        VALIDATION = "validation", "Validation"
        TEST = "test", "Test"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    collection = models.ForeignKey(
        DatasetCollection, on_delete=models.CASCADE, related_name="samples"
    )
    filename = models.CharField(max_length=160)
    split = models.CharField(max_length=16, choices=Split, default=Split.TRAIN, db_index=True)
    label = models.CharField(max_length=64, default="good", db_index=True)
    is_anomalous = models.BooleanField(default=False)
    regions = models.JSONField(default=list)
    capture_conditions = models.JSONField(default=dict)
    image_sha256 = models.CharField(max_length=64, db_index=True)
    perceptual_hash = models.CharField(max_length=16, blank=True, db_index=True)
    duplicate_of = models.CharField(max_length=64, blank=True)
    storage_path = models.CharField(max_length=260)
    source_origin = models.CharField(max_length=120, default="manual_upload")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["collection", "split", "label"], name="dataset_sample_split_idx"),
        ]


class OperatorCorrection(models.Model):
    class ApprovalStatus(models.TextChoices):
        PENDING = "pending", "Pending engineering approval"
        APPROVED = "approved", "Approved for dataset"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.ForeignKey(
        Inspection, on_delete=models.CASCADE, related_name="corrections"
    )
    operator_name = models.CharField(max_length=60)
    machine_decision = models.CharField(max_length=8)
    corrected_label = models.CharField(max_length=64)
    is_anomalous = models.BooleanField(default=True)
    regions = models.JSONField(default=list)
    rationale = models.CharField(max_length=500)
    approval_status = models.CharField(
        max_length=24, choices=ApprovalStatus, default=ApprovalStatus.PENDING, db_index=True
    )
    reviewed_by = models.CharField(max_length=60, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    promoted_sample = models.ForeignKey(
        DatasetSample, null=True, blank=True, on_delete=models.SET_NULL, related_name="source_corrections"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")


class IndustrialCommandAudit(models.Model):
    class Protocol(models.TextChoices):
        OT_SIMULATOR = "ot_simulator", "OT Simulator"
        OPCUA = "opcua_40100_1", "OPC UA (OPC 40100-1)"
        MQTT = "mqtt", "MQTT Telemetry"
        PLC_ADAPTER = "plc_adapter", "Physical Controller Adapter"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        QUEUED_OFFLINE = "queued_offline", "Queued offline"
        RECOVERED = "recovered", "Recovered"
        FAILED = "failed", "Failed"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    protocol = models.CharField(max_length=24, choices=Protocol, db_index=True)
    direction = models.CharField(max_length=12, default="outbound")
    action = models.CharField(max_length=64)
    correlation_id = models.CharField(max_length=64, db_index=True)
    recipe = models.ForeignKey(
        InspectionRecipe, null=True, blank=True, on_delete=models.SET_NULL, related_name="industrial_commands"
    )
    inspection = models.ForeignKey(
        Inspection, null=True, blank=True, on_delete=models.SET_NULL, related_name="industrial_commands"
    )
    dry_run = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.ACKNOWLEDGED, db_index=True)
    ack_id = models.CharField(max_length=64, blank=True)
    payload = models.JSONField(default=dict)
    response = models.JSONField(default=dict)
    error = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["protocol", "status", "-created_at"], name="ind_cmd_proto_status_idx"),
        ]
