"""Move events from the outbox table to whoever delivers them (Redis), oldest first."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from flask import Flask
from sqlalchemy import select

from app.extensions import db
from app.models import OutboxEvent

logger = logging.getLogger("app.outbox")


class PublishError(Exception):
    """The event could not be handed over (Redis is down, a timeout, ...). Try again later."""


class Publisher(Protocol):
    def publish(self, event: OutboxEvent) -> None: ...


def _now() -> datetime:
    return datetime.now(UTC)


def relay_once(
    app: Flask,
    publisher: Publisher,
    batch_size: int,
    now: Callable[[], datetime] = _now,
) -> int:
    """Send up to `batch_size` waiting events. Returns how many were sent."""
    with app.app_context():
        # FOR UPDATE: a second relay started by mistake waits here until we commit, and then
        # finds these rows already published. Nothing is sent twice, and the order is kept.
        waiting = db.session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.seq)
            .limit(batch_size)
            .with_for_update()
        ).all()
        sent = 0
        try:
            for event in waiting:
                publisher.publish(event)
                event.published_at = now()
                sent += 1
        except PublishError as exc:
            # Stop at the first failure: skipping it would send the later events first.
            logger.warning("could not publish event seq=%s, will retry: %s", event.seq, exc)
        # Only now do we write down what was sent. If we die before this line, the events go
        # out again next time: delivery is "at least once", never "lost".
        db.session.commit()
        return sent


def run(
    app: Flask,
    publisher: Publisher,
    stop: threading.Event,
    batch_size: int,
    poll_seconds: float,
    once: bool = False,
) -> None:
    """The relay's main loop. Returns when `stop` is set (or when the table is empty if `once`)."""
    while not stop.is_set():
        try:
            sent = relay_once(app, publisher, batch_size)
        except Exception:
            logger.exception("outbox relay failed, will retry")
            sent = 0
            if once:
                raise
        # A full batch means there is probably more waiting: go again at once.
        if sent == batch_size:
            continue
        if once:
            return
        # Waiting on the event (not time.sleep) lets a stop signal interrupt the wait at once.
        stop.wait(poll_seconds)
