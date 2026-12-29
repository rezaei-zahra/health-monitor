"""Read an entry of the events stream. Anything that does not look right is refused here,
so the rest of the service can trust what it gets (and a bad entry cannot do harm later)."""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

STATE_CHANGED = "target.state_changed"
STATES = ("unknown", "up", "degraded", "down")
MAX_PAYLOAD_BYTES = 4096
MAX_NAME = 100
MAX_REASON = 200


class InvalidEventError(ValueError):
    """The entry is broken. Trying again will not help."""


class UnsupportedEventError(Exception):
    """The entry is fine, but it is a kind of event this service does not know. Skip it."""


@dataclass(frozen=True)
class StateChange:
    event_id: uuid.UUID
    target_id: uuid.UUID
    target_name: str
    previous: str
    state: str
    at: datetime
    reason: str | None


def _field(fields: Mapping, name: str) -> str:
    """One field of the entry as text. Redis hands us bytes unless asked to decode."""
    value = fields.get(name.encode(), fields.get(name))
    if value is None:
        raise InvalidEventError(f"the entry has no {name}")
    if isinstance(value, bytes):
        try:
            return value.decode()
        except UnicodeDecodeError:
            raise InvalidEventError(f"{name} is not valid text") from None
    return value


def _uuid(value: object, name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise InvalidEventError(f"{name} is not a UUID") from None


def _text(payload: dict, key: str, longest: int, required: bool = True) -> str | None:
    value = payload.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value or len(value) > longest:
        raise InvalidEventError(f"{key} must be text of 1 to {longest} characters")
    return value


def _state(payload: dict, key: str) -> str:
    value = payload.get(key)
    if value not in STATES:
        raise InvalidEventError(f"{key} must be one of {', '.join(STATES)}")
    return value


def _time(payload: dict, key: str) -> datetime:
    value = payload.get(key)
    try:
        moment = datetime.fromisoformat(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise InvalidEventError(f"{key} is not a time") from None
    if moment.tzinfo is None:
        raise InvalidEventError(f"{key} has no time zone")
    return moment.astimezone(UTC)


def parse_entry(fields: Mapping) -> StateChange:
    event_id = _uuid(_field(fields, "event_id"), "event_id")
    event_type = _field(fields, "type")
    if event_type != STATE_CHANGED:
        raise UnsupportedEventError(f"unknown event type {event_type!r}")
    raw = _field(fields, "payload")
    if len(raw.encode()) > MAX_PAYLOAD_BYTES:
        raise InvalidEventError("payload is too big")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise InvalidEventError("payload is not valid JSON") from None
    if not isinstance(payload, dict):
        raise InvalidEventError("payload must be a JSON object")
    return StateChange(
        event_id=event_id,
        target_id=_uuid(payload.get("target_id"), "target_id"),
        target_name=_text(payload, "target_name", MAX_NAME),
        previous=_state(payload, "from"),
        state=_state(payload, "to"),
        at=_time(payload, "at"),
        reason=_text(payload, "reason", MAX_REASON, required=False),
    )
