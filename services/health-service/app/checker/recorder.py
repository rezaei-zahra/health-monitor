"""Write what the checker learns into the database: results, current health, incidents."""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from flask import Flask
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.checker.runner import CheckOutcome
from app.checker.state import Health, State
from app.extensions import db
from app.models import CheckResult, Incident, Target, TargetHealth
from app.outbox.events import state_changed

logger = logging.getLogger("app.checker")

MAX_TEXT = 200  # the size of the `error` and `reason` columns


def _now() -> datetime:
    return datetime.now(UTC)


def _short(text: str | None) -> str | None:
    return text[:MAX_TEXT] if text else None


def _store_health(outcome: CheckOutcome, checked_at: datetime) -> str:
    """Store the new health and return the state that was stored before ("unknown" if none)."""
    health = outcome.transition.health
    row = db.session.get(TargetHealth, outcome.target.id)

    if row is None:
        db.session.add(
            TargetHealth(
                target_id=outcome.target.id,
                state=health.state.value,
                failures=health.failures,
                successes=health.successes,
                state_since=checked_at,
                updated_at=checked_at,
            )
        )
        return State.UNKNOWN.value

    previous = row.state

    if row.state != health.state.value:
        row.state_since = checked_at

    row.state = health.state.value
    row.failures = health.failures
    row.successes = health.successes
    row.updated_at = checked_at

    return previous


def _announce_state_change(
    outcome: CheckOutcome,
    previous: str,
    checked_at: datetime,
) -> None:
    """Leave a message for the other services, in the same transaction as the change.

    We compare with what the database held, not with what the checker remembers, so a change
    can never be missed because an earlier write was lost. (Same idea as the incidents.)
    """
    state = outcome.transition.health.state.value

    if state == previous:
        return

    db.session.add(
        state_changed(
            target_id=outcome.target.id,
            target_name=outcome.target.name,
            previous=previous,
            state=state,
            at=checked_at,
            reason=_short(outcome.result.error),
        )
    )


def _reconcile_incident(outcome: CheckOutcome, checked_at: datetime) -> None:
    """Make the incidents agree with the state, whatever happened before.

    We look at the state itself, not at "did it just change". So if an earlier write was
    lost, the next result repairs the books instead of leaving a hole forever.
    """
    open_incident = db.session.scalar(
        select(Incident).where(
            Incident.target_id == outcome.target.id,
            Incident.ended_at.is_(None),
        )
    )
    is_down = outcome.transition.health.state is State.DOWN

    if is_down and open_incident is None:
        db.session.add(
            Incident(
                target_id=outcome.target.id,
                started_at=checked_at,
                reason=_short(outcome.result.error),
            )
        )
    elif not is_down and open_incident is not None:
        open_incident.ended_at = checked_at


def make_recorder(
    app: Flask,
    now: Callable[[], datetime] = _now,
) -> Callable[[CheckOutcome], None]:
    def record(outcome: CheckOutcome) -> None:
        # One app context (and so one session) per outcome, closed when we leave it.
        with app.app_context():
            checked_at = now()

            # The whole unit of work is inside the try: SQLAlchemy sends the INSERT as soon as
            # a query needs it ("autoflush"), long before commit, so the error can come from
            # any line below.
            try:
                db.session.add(
                    CheckResult(
                        target_id=outcome.target.id,
                        checked_at=checked_at,
                        ok=outcome.result.ok,
                        status_code=outcome.result.status_code,
                        latency_ms=outcome.result.latency_ms,
                        error=_short(outcome.result.error),
                    )
                )

                previous = _store_health(outcome, checked_at)
                _announce_state_change(outcome, previous, checked_at)
                _reconcile_incident(outcome, checked_at)

                db.session.commit()

            except IntegrityError:
                db.session.rollback()

                # Most likely someone deleted the target while its probe was running.
                if db.session.get(Target, outcome.target.id) is None:
                    logger.warning(
                        "target=%s no longer exists, result dropped",
                        outcome.target.name,
                    )
                    return

                raise

    return record


def load_health(app: Flask) -> dict[uuid.UUID, Health]:
    """The health stored by an earlier run, so a restarted checker carries on."""
    with app.app_context():
        rows = db.session.scalars(select(TargetHealth)).all()

        return {
            row.target_id: Health(
                state=State(row.state),
                failures=row.failures,
                successes=row.successes,
            )
            for row in rows
        }
