from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

MAX_ATTEMPTS = 3
RETRY_DELAY = timedelta(milliseconds=450)
ACK_DELAY = timedelta(milliseconds=650)
TTL = timedelta(seconds=4)
MODES = {"normal", "delayed", "timeout", "disconnected", "duplicate"}


@dataclass(frozen=True)
class Ack:
    message_id: UUID


def apply_once(delivery, now):
    if delivery.applied_at is None:
        delivery.applied_at = now
    else:
        delivery.duplicate_count += 1


def transmit(delivery, mode, now) -> Ack | None:
    if mode == "disconnected":
        return None
    apply_once(delivery, now)
    if mode == "duplicate":
        apply_once(delivery, now)
    if mode in {"timeout", "delayed"}:
        return None
    return Ack(delivery.id)


def acknowledge(delivery, ack, now):
    if ack is None or ack.message_id != delivery.id:
        return False
    delivery.status = "acknowledged"
    delivery.acknowledged_at = now
    delivery.error = ""
    return True


def advance(delivery, mode, now):
    if delivery.status != "pending":
        return
    if now >= delivery.expires_at or (delivery.attempts >= MAX_ATTEMPTS and now >= delivery.next_attempt):
        delivery.status = "failed" if delivery.error == "disconnected" else "timeout"
        delivery.error = delivery.error or "expired"
        delivery.events.append({"at": now.isoformat(), "status": delivery.status})
    elif (mode == "delayed" and delivery.applied_at is not None
          and now >= delivery.applied_at + ACK_DELAY):
        acknowledge(delivery, Ack(delivery.id), now)
        delivery.events.append({"at": now.isoformat(), "mode": mode, "status": delivery.status})
    elif now >= delivery.next_attempt:
        delivery.attempts += 1
        already_applied = delivery.applied_at is not None
        ack = transmit(delivery, mode, now)
        if not acknowledge(delivery, ack, now):
            delivery.error = "disconnected" if mode == "disconnected" else "ack_timeout"
            delivery.next_attempt = now + RETRY_DELAY
        delivery.events.append({
            "attempt": delivery.attempts, "at": now.isoformat(), "mode": mode,
            "status": delivery.status, "error": delivery.error,
            "message_id": str(delivery.id), "inspection_id": str(delivery.inspection_id),
            "decision": delivery.inspection.decision,
            "applied": not already_applied and delivery.applied_at is not None,
        })
    else:
        return
    delivery.save()
