"""Extensible industrial integration layer: OT simulator, OPC 40100-1 (OPC UA for Machine Vision), MQTT, and PLC adapter contract.

Safety & commissioning invariants:
- Dry-run mode is enabled by default (`dry_run=True`) across all industrial interfaces.
- Vision outputs MUST NEVER substitute machine safety functions or emergency stop circuits (ISO 13849 / IEC 62061).
- In-process OPC UA / MQTT loopback harnesses are explicitly flagged as simulated/loopback rather than commissioned physical PLCs.
"""
from __future__ import annotations

import importlib.util
import json
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from django.db import transaction

from . import plant_ops, station
from .models import IndustrialCommandAudit, Inspection, InspectionRecipe

SAFETY_NOTICE = (
    "Vision outputs operate in dry-run by default and MUST NEVER replace machine safety "
    "interlocks, light curtains, or emergency stop circuits."
)

# OPC 40100-1 (OPC UA for Machine Vision — Part 1) VisionAutomaticModeStateMachine states
OPCUA_VISION_STATES = (
    "Preoperational",
    "Halted",
    "Ready",
    "SingleExecution",
    "ContinuousExecution",
    "Error",
)


class IndustrialAdapter(ABC):
    protocol_id: str

    @abstractmethod
    def status(self) -> dict:
        """Return honest adapter status, commissioning state, and safety flags."""


class OpcUaVisionServerAdapter(IndustrialAdapter):
    """OPC 40100-1 (OPC UA for Machine Vision) interface & loopback test client.

    Implements standardized object namespaces and method semantics:
    - VisionAutomaticModeStateMachine: Preoperational / Halted / Ready / SingleExecution / Error
    - RecipeManagementType: GetRecipeList, PrepareRecipe, UnprepareRecipe
    - ResultManagementType: StartSingleJob, GetResultById, GetResultListFiltered,
      AcknowledgeResult, ReleaseResultHandle
    """

    protocol_id = IndustrialCommandAudit.Protocol.OPCUA
    _state: str = "Ready"
    _prepared_recipe_id: str | None = None
    _connected: bool = True
    _last_error: str = ""
    _handles: dict[str, dict] = {}

    def __init__(self, *, dry_run: bool = True):
        self.dry_run = dry_run

    def status(self) -> dict:
        active = plant_ops.get_active_recipe()
        prepared = None
        if self._prepared_recipe_id:
            prepared = InspectionRecipe.objects.filter(pk=self._prepared_recipe_id).first()
        elif active is not None:
            prepared = active

        queued = IndustrialCommandAudit.objects.filter(
            protocol=self.protocol_id, status=IndustrialCommandAudit.Status.QUEUED_OFFLINE
        ).count()
        return {
            "protocol": self.protocol_id,
            "standard": "OPC 40100-1 (OPC UA for Machine Vision - Part 1)",
            "transport_mode": "loopback_test_harness",
            "physical_plc_commissioned": False,
            "external_asyncua_available": importlib.util.find_spec("asyncua") is not None,
            "connected": self._connected,
            "dry_run": self.dry_run,
            "vision_state": self._state,
            "prepared_recipe": (
                {"id": str(prepared.id), "name": prepared.name, "product_code": prepared.product_code}
                if prepared
                else None
            ),
            "queued_offline_events": queued,
            "last_error": self._last_error,
            "safety_notice": SAFETY_NOTICE,
            "methods": [
                "GetRecipeList",
                "PrepareRecipe",
                "UnprepareRecipe",
                "StartSingleJob",
                "GetResultById",
                "GetResultListFiltered",
                "AcknowledgeResult",
                "ReleaseResultHandle",
                "PublishError",
                "SimulateTimeout",
                "ResetError",
                "SimulateDisconnect",
                "Reconnect",
            ],
        }

    def _audit(
        self,
        action: str,
        *,
        status: str,
        payload: dict,
        response: dict,
        recipe: InspectionRecipe | None = None,
        inspection: Inspection | None = None,
        error: str = "",
        ack_id: str = "",
        direction: str = "inbound",
    ) -> IndustrialCommandAudit:
        return IndustrialCommandAudit.objects.create(
            protocol=self.protocol_id,
            direction=direction,
            action=action,
            correlation_id=str(uuid.uuid4()),
            recipe=recipe,
            inspection=inspection,
            dry_run=self.dry_run,
            status=status,
            ack_id=ack_id,
            payload=payload,
            response=response,
            error=error[:160],
        )

    @transaction.atomic
    def execute_command(self, method: str, params: dict | None = None) -> dict:
        params = params if isinstance(params, dict) else {}
        method = str(method or "").strip()

        if method == "SimulateDisconnect":
            self._connected = False
            self._state = "Halted"
            self._last_error = "Simulated OPC UA session disconnect"
            resp = {"vision_state": self._state, "connected": False}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "Reconnect":
            self._connected = True
            self._state = "Ready"
            self._last_error = ""
            recovered = self.recover_offline_events()
            resp = {"vision_state": self._state, "connected": True, "recovered_events": recovered}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if not self._connected:
            resp = {"queued": True, "reason": "OPC UA session disconnected; queued for recovery"}
            audit = self._audit(
                method,
                status=IndustrialCommandAudit.Status.QUEUED_OFFLINE,
                payload=params,
                response=resp,
                error="opcua_disconnected",
            )
            return {"ok": False, "queued_offline": True, "audit_id": str(audit.id), "error": resp["reason"]}

        if method == "ResetError":
            self._state = "Ready"
            self._last_error = ""
            resp = {"vision_state": self._state}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "PublishError":
            code = str(params.get("error_code") or "VISION_CAMERA_FAULT").strip()[:48]
            detail = str(params.get("detail") or "Reported optical or inspection fault").strip()[:160]
            self._state = "Error"
            self._last_error = f"{code}: {detail}"
            resp = {"vision_state": self._state, "error_code": code, "detail": detail, "dry_run": self.dry_run}
            audit = self._audit(
                method,
                status=IndustrialCommandAudit.Status.ACKNOWLEDGED,
                payload=params,
                response=resp,
                error=self._last_error,
                direction="outbound",
            )
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "SimulateTimeout":
            timeout_ms = int(params.get("timeout_ms") or 4000)
            self._state = "Error"
            self._last_error = f"OPC UA ACK timeout after {timeout_ms} ms"
            resp = {"vision_state": self._state, "timeout_ms": timeout_ms, "retry_recommended": True}
            audit = self._audit(
                method,
                status=IndustrialCommandAudit.Status.FAILED,
                payload=params,
                response=resp,
                error=self._last_error,
            )
            return {"ok": False, "method": method, "timeout": True, "audit_id": str(audit.id), "error": self._last_error, "result": resp}

        if method == "GetRecipeList":
            items = [
                {
                    "ExternalId": r.product_code,
                    "InternalId": str(r.id),
                    "Name": r.name,
                    "IsPrepared": str(r.id) == self._prepared_recipe_id or r.is_active,
                    "DryRun": r.plc_dry_run,
                }
                for r in InspectionRecipe.objects.select_related("plant").all()[:50]
            ]
            resp = {"recipes": items}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response={"count": len(items)})
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "PrepareRecipe":
            recipe_id = params.get("recipe_id") or params.get("InternalId")
            external_id = params.get("product_code") or params.get("ExternalId")
            recipe = None
            if recipe_id:
                recipe = InspectionRecipe.objects.filter(pk=recipe_id).first()
            elif external_id:
                recipe = InspectionRecipe.objects.filter(product_code__iexact=str(external_id).strip()).first()
            if recipe is None:
                err = "Requested recipe is not authorized or does not exist"
                audit = self._audit(method, status=IndustrialCommandAudit.Status.REJECTED, payload=params, response={}, error=err)
                return {"ok": False, "audit_id": str(audit.id), "error": err}
            plant_ops.activate_recipe(recipe.id)
            self._prepared_recipe_id = str(recipe.id)
            self._state = "Ready"
            resp = {
                "InternalId": str(recipe.id),
                "ExternalId": recipe.product_code,
                "Name": recipe.name,
                "vision_state": self._state,
                "dry_run": recipe.plc_dry_run,
            }
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp, recipe=recipe)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "UnprepareRecipe":
            self._prepared_recipe_id = None
            resp = {"prepared_recipe": None, "vision_state": self._state}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "StartSingleJob":
            self._state = "SingleExecution"
            job_id = str(params.get("job_id") or uuid.uuid4())
            part_id = str(params.get("part_id") or f"OPC-{job_id[:8].upper()}")[:100]
            available = station.files()
            image_name = str(params.get("image") or (available[0] if available else ""))
            if not image_name or image_name not in available:
                self._state = "Error"
                self._last_error = "No valid capture image available for StartSingleJob"
                audit = self._audit(
                    method,
                    status=IndustrialCommandAudit.Status.FAILED,
                    payload=params,
                    response={"vision_state": self._state},
                    error=self._last_error,
                )
                return {"ok": False, "audit_id": str(audit.id), "error": self._last_error}

            try:
                job_uuid = uuid.UUID(job_id)
            except ValueError:
                job_uuid = uuid.uuid4()
                job_id = str(job_uuid)

            record, _created = station.submit(job_uuid, part_id, image_name)
            self._state = "Ready"
            handle_id = f"hdl-{record.id.hex[:12]}"
            result_pkg = {
                "ResultId": str(record.id),
                "JobId": job_id,
                "ResultHandle": handle_id,
                "PartId": record.part_id,
                "ExternalRecipeId": record.recipe.product_code if record.recipe else "DEFAULT",
                "ResultState": "Completed",
                "ProcessingResult": record.decision,
                "Score": record.score,
                "Threshold": record.threshold,
                "InferenceMs": record.inference_ms,
                "ImageSha256": record.image_sha256,
                "DryRun": self.dry_run,
                "ResultReady": True,
                "TimestampUtc": record.created_at.isoformat(),
            }
            self._handles[handle_id] = result_pkg
            audit = self._audit(
                method,
                status=IndustrialCommandAudit.Status.ACKNOWLEDGED,
                payload=params,
                response=result_pkg,
                recipe=record.recipe,
                inspection=record,
                ack_id=handle_id,
            )
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": result_pkg}

        if method == "GetResultById":
            result_id = str(params.get("result_id") or params.get("ResultId") or "").strip()
            rec = Inspection.objects.select_related("recipe", "delivery").defer("preview").filter(pk=result_id).first()
            if rec is None:
                err = "ResultId not found"
                audit = self._audit(method, status=IndustrialCommandAudit.Status.FAILED, payload=params, response={}, error=err)
                return {"ok": False, "audit_id": str(audit.id), "error": err}
            resp = {
                "ResultId": str(rec.id),
                "PartId": rec.part_id,
                "ProcessingResult": rec.decision,
                "Score": rec.score,
                "Threshold": rec.threshold,
                "ImageSha256": rec.image_sha256,
                "DeliveryStatus": rec.delivery.status,
                "DryRun": self.dry_run,
            }
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp, inspection=rec)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "GetResultListFiltered":
            decision_filter = str(params.get("decision") or "").upper()
            limit = min(max(int(params.get("limit") or 10), 1), 50)
            qs = Inspection.objects.defer("preview").order_by("-created_at")
            if decision_filter in {"PASS", "FAIL", "ERROR"}:
                qs = qs.filter(decision=decision_filter)
            items = [
                {
                    "ResultId": str(r.id),
                    "PartId": r.part_id,
                    "ProcessingResult": r.decision,
                    "Score": r.score,
                    "CreatedAt": r.created_at.isoformat(),
                }
                for r in qs[:limit]
            ]
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response={"count": len(items)})
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": {"items": items}}

        if method == "AcknowledgeResult":
            result_id = str(params.get("result_id") or params.get("ResultId") or "").strip()
            ack_token = str(params.get("ack_id") or f"ack-{uuid.uuid4().hex[:10]}")
            rec = Inspection.objects.defer("preview").filter(pk=result_id).first() if result_id else None
            resp = {"ResultId": result_id, "AckId": ack_token, "AcknowledgedAt": datetime.now(timezone.utc).isoformat()}
            audit = self._audit(
                method,
                status=IndustrialCommandAudit.Status.ACKNOWLEDGED,
                payload=params,
                response=resp,
                inspection=rec,
                ack_id=ack_token,
            )
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        if method == "ReleaseResultHandle":
            handle = str(params.get("handle") or params.get("ResultHandle") or "").strip()
            existed = handle in self._handles
            self._handles.pop(handle, None)
            resp = {"ResultHandle": handle, "released": existed}
            audit = self._audit(method, status=IndustrialCommandAudit.Status.ACKNOWLEDGED, payload=params, response=resp)
            return {"ok": True, "method": method, "audit_id": str(audit.id), "result": resp}

        err = f"Unsupported OPC 40100-1 method: {method}"
        audit = self._audit(method, status=IndustrialCommandAudit.Status.REJECTED, payload=params, response={}, error=err)
        return {"ok": False, "audit_id": str(audit.id), "error": err}

    def recover_offline_events(self) -> int:
        queued = list(
            IndustrialCommandAudit.objects.filter(
                protocol=self.protocol_id, status=IndustrialCommandAudit.Status.QUEUED_OFFLINE
            ).order_by("created_at")[:50]
        )
        for item in queued:
            item.status = IndustrialCommandAudit.Status.RECOVERED
            item.error = ""
            item.save(update_fields=["status", "error"])
        return len(queued)


class MqttTelemetryAdapter(IndustrialAdapter):
    """MQTT event and telemetry publisher with offline outbox queuing and recovery."""

    protocol_id = IndustrialCommandAudit.Protocol.MQTT
    _connected: bool = True

    def __init__(self, *, dry_run: bool = True, topic_prefix: str = "visionline"):
        self.dry_run = dry_run
        self.topic_prefix = topic_prefix

    def build_topic(self, channel: str, recipe: InspectionRecipe | None = None) -> str:
        active = recipe or plant_ops.get_active_recipe()
        if active is None:
            return f"{self.topic_prefix}/default/line-a/station-01/{channel}"

        def _slug(s: str) -> str:
            return "".join(c if c.isalnum() or c in "-_" else "-" for c in (s or "default").lower()).strip("-") or "default"

        return (
            f"{self.topic_prefix}/{_slug(active.plant.plant_name)}/"
            f"{_slug(active.plant.line_name)}/{_slug(active.plant.station_name)}/{channel}"
        )

    def status(self) -> dict:
        queued = IndustrialCommandAudit.objects.filter(
            protocol=self.protocol_id, status=IndustrialCommandAudit.Status.QUEUED_OFFLINE
        ).count()
        return {
            "protocol": self.protocol_id,
            "transport_mode": "loopback_outbox_harness",
            "broker_commissioned": False,
            "connected": self._connected,
            "dry_run": self.dry_run,
            "topic_template": f"{self.topic_prefix}/<plant>/<line>/<station>/<events|results|alarms|heartbeat>",
            "queued_offline_events": queued,
            "safety_notice": SAFETY_NOTICE,
        }

    def set_connected(self, connected: bool) -> dict:
        self._connected = bool(connected)
        recovered = self.recover_offline_events() if self._connected else 0
        return {"connected": self._connected, "recovered_events": recovered}

    def publish_event(
        self,
        channel: str,
        event_payload: dict,
        *,
        qos: int = 1,
        retain: bool = False,
        recipe: InspectionRecipe | None = None,
        inspection: Inspection | None = None,
    ) -> dict:
        if channel not in {"events", "results", "alarms", "heartbeat"}:
            raise ValueError("MQTT channel must be one of events, results, alarms, heartbeat")
        if qos not in {0, 1, 2}:
            raise ValueError("MQTT QoS must be 0, 1, or 2")
        topic = self.build_topic(channel, recipe=recipe)
        envelope = {
            "topic": topic,
            "qos": qos,
            "retain": bool(retain),
            "dry_run": self.dry_run,
            "published_at": datetime.now(timezone.utc).isoformat(),
            "payload": event_payload,
        }
        # Validate strict JSON serializability
        json.dumps(envelope, allow_nan=False)

        if not self._connected:
            audit = IndustrialCommandAudit.objects.create(
                protocol=self.protocol_id,
                direction="outbound",
                action=f"publish:{channel}",
                correlation_id=str(uuid.uuid4()),
                recipe=recipe,
                inspection=inspection,
                dry_run=self.dry_run,
                status=IndustrialCommandAudit.Status.QUEUED_OFFLINE,
                payload=envelope,
                response={"queued": True},
                error="mqtt_broker_disconnected",
            )
            return {"ok": False, "queued_offline": True, "audit_id": str(audit.id), "topic": topic}

        ack_id = f"mqtt-{uuid.uuid4().hex[:10]}"
        audit = IndustrialCommandAudit.objects.create(
            protocol=self.protocol_id,
            direction="outbound",
            action=f"publish:{channel}",
            correlation_id=str(uuid.uuid4()),
            recipe=recipe,
            inspection=inspection,
            dry_run=self.dry_run,
            status=IndustrialCommandAudit.Status.ACKNOWLEDGED,
            ack_id=ack_id,
            payload=envelope,
            response={"broker_ack": ack_id, "mode": "loopback_outbox_harness"},
        )
        return {"ok": True, "audit_id": str(audit.id), "ack_id": ack_id, "topic": topic, "dry_run": self.dry_run}

    def recover_offline_events(self) -> int:
        queued = list(
            IndustrialCommandAudit.objects.filter(
                protocol=self.protocol_id, status=IndustrialCommandAudit.Status.QUEUED_OFFLINE
            ).order_by("created_at")[:100]
        )
        for item in queued:
            item.status = IndustrialCommandAudit.Status.RECOVERED
            item.ack_id = f"mqtt-rec-{uuid.uuid4().hex[:8]}"
            item.error = ""
            item.save(update_fields=["status", "ack_id", "error"])
        return len(queued)


class PhysicalControllerAdapterContract(IndustrialAdapter):
    """Contract for site-specific PLC/IO controllers (Modbus TCP / EtherNet/IP / PROFINET).

    Always defaults to dry-run and explicitly forbids acting as a machine safety controller.
    """

    protocol_id = IndustrialCommandAudit.Protocol.PLC_ADAPTER

    def status(self) -> dict:
        return {
            "protocol": self.protocol_id,
            "transport_mode": "dry_run_contract_only",
            "physical_plc_commissioned": False,
            "dry_run": True,
            "supported_targets": ["OT Simulator (verified)", "OPC 40100-1 Loopback (verified)", "External PLC (requires site commissioning)"],
            "safety_notice": SAFETY_NOTICE,
        }


opcua_adapter = OpcUaVisionServerAdapter(dry_run=True)
mqtt_adapter = MqttTelemetryAdapter(dry_run=True)
plc_contract = PhysicalControllerAdapterContract()


def run_opcua_client_selftest() -> dict:
    """Execute a complete reproducible OPC 40100-1 loopback test client handshake.

    Exercises recipe discovery, recipe preparation, single job execution, result retrieval,
    ACK confirmation, handle release, fault/timeout reset, disconnect queuing, and recovery.
    Explicitly tagged as loopback_test_harness (NOT a commissioned physical PLC).
    """
    _, active_recipe = plant_ops.ensure_default_plant_and_recipe()
    opcua_adapter._connected = True
    opcua_adapter._state = "Ready"
    steps: list[dict] = []

    def _step(name: str, method: str, params: dict | None = None, *, expect_ok: bool = True) -> dict:
        res = opcua_adapter.execute_command(method, params or {})
        passed = bool(res.get("ok")) is expect_ok
        steps.append({
            "step": name,
            "method": method,
            "passed": passed,
            "audit_id": res.get("audit_id"),
            "summary": res.get("error") or str(res.get("result", {}).get("ProcessingResult") or res.get("result", {}).get("vision_state") or "OK"),
        })
        return res

    _step("list_recipes", "GetRecipeList")
    _step("prepare_recipe", "PrepareRecipe", {"ExternalId": active_recipe.product_code})
    job = _step("start_single_job", "StartSingleJob", {"part_id": f"SELFTEST-{uuid.uuid4().hex[:6].upper()}"})
    if job.get("ok"):
        rid = job["result"]["ResultId"]
        hdl = job["result"]["ResultHandle"]
        _step("get_result", "GetResultById", {"ResultId": rid})
        _step("ack_result", "AcknowledgeResult", {"ResultId": rid})
        _step("release_handle", "ReleaseResultHandle", {"ResultHandle": hdl})
    _step("simulate_timeout", "SimulateTimeout", {"timeout_ms": 1500}, expect_ok=False)
    _step("reset_error", "ResetError")
    _step("simulate_disconnect", "SimulateDisconnect")
    _step("queue_while_offline", "GetRecipeList", expect_ok=False)
    _step("reconnect_and_recover", "Reconnect")

    all_passed = all(s["passed"] for s in steps)
    return {
        "passed": all_passed,
        "transport_mode": "loopback_test_harness",
        "physical_plc_commissioned": False,
        "dry_run": opcua_adapter.dry_run,
        "total_steps": len(steps),
        "passed_steps": sum(1 for s in steps if s["passed"]),
        "steps": steps,
        "safety_notice": SAFETY_NOTICE,
    }


def industrial_overview() -> dict:
    """Return combined status across OT simulator, OPC 40100-1, MQTT, PLC contract, and recent audit log."""
    recent_audit = [
        {
            "id": str(ev.id),
            "protocol": ev.protocol,
            "direction": ev.direction,
            "action": ev.action,
            "status": ev.status,
            "dry_run": ev.dry_run,
            "ack_id": ev.ack_id,
            "error": ev.error,
            "correlation_id": ev.correlation_id,
            "created_at": ev.created_at.isoformat(),
        }
        for ev in IndustrialCommandAudit.objects.order_by("-created_at")[:25]
    ]
    return {
        "safety_notice": SAFETY_NOTICE,
        "dry_run_default": True,
        "opcua": opcua_adapter.status(),
        "mqtt": mqtt_adapter.status(),
        "plc_adapter": plc_contract.status(),
        "recent_audit": recent_audit,
    }
