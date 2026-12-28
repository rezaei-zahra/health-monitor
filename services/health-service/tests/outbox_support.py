"""Helpers shared by the outbox tests."""

import uuid
from datetime import UTC, datetime

from app.extensions import db
from app.outbox.events import state_changed
from app.outbox.relay import PublishError

T0 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


class FakePublisher:
    """Remembers what it was given. `fail_on` is the position (0, 1, ...) that will fail."""

    def __init__(self, fail_on=None, error=None):
        self.sent: list[str] = []
        self.fail_on = fail_on
        self.error = error or PublishError("redis is down")

    def publish(self, event) -> None:
        if self.fail_on is not None and len(self.sent) == self.fail_on:
            raise self.error
        self.sent.append(event.payload["n"])


def add_events(count: int, start: int = 1) -> None:
    for n in range(start, start + count):
        event = state_changed(
            target_id=uuid.uuid4(),
            target_name=f"t{n}",
            previous="up",
            state="down",
            at=T0,
            reason=None,
        )
        event.payload = event.payload | {"n": n}
        db.session.add(event)
        db.session.commit()
