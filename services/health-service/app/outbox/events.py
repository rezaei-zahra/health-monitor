"""What we tell other services. Pure code: it builds the rows, it does not store or send them."""

import uuid
from datetime import UTC, datetime

from app.models import OutboxEvent

STATE_CHANGED = "target.state_changed"


def state_changed(
    *,
    target_id: uuid.UUID,
    target_name: str,
    previous: str,
    state: str,
    at: datetime,
    reason: str | None,
) -> OutboxEvent:
    """The event for "this target went from `previous` to `state`".

    The payload holds only text, numbers and null, so it can be stored as JSON and sent over
    Redis as it is. Names are ids and plain words: a consumer needs nothing from our database
    to read it.
    """
    return OutboxEvent(
        event_type=STATE_CHANGED,
        created_at=at,
        payload={
            "target_id": str(target_id),
            "target_name": target_name,
            "from": previous,
            "to": state,
            "at": at.astimezone(UTC).isoformat(),
            "reason": reason,
        },
    )
