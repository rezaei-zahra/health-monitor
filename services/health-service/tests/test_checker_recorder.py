from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.checker.probe import ProbeResult, ProbeTarget
from app.checker.recorder import load_health, make_recorder
from app.checker.runner import CheckOutcome
from app.checker.state import Health, State, Transition
from app.extensions import db
from app.models import CheckResult, Incident, TargetHealth
from app.services import target_service
from app.views.target import TargetCreate

T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


class Clock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def target(tables):
    row = target_service.create_target(TargetCreate(name="sample", url="http://sample.test/health"))
    return ProbeTarget(
        id=row.id,
        name=row.name,
        url=row.url,
        interval_seconds=row.interval_seconds,
        timeout_seconds=row.timeout_seconds,
        expected_status=row.expected_status,
    )


@pytest.fixture
def record(tables, clock):
    return make_recorder(tables, now=clock)


def outcome(target, state, previous=None, error=None, failures=0, successes=0) -> CheckOutcome:
    ok = error is None
    result = ProbeResult(ok=ok, status_code=200 if ok else 503, latency_ms=12.5, error=error)
    transition = Transition(
        health=Health(state=state, failures=failures, successes=successes),
        previous=previous or state,
    )
    return CheckOutcome(target=target, result=result, transition=transition)


def count(model) -> int:
    return db.session.scalar(select(func.count()).select_from(model))


def incidents() -> list[Incident]:
    return list(db.session.scalars(select(Incident).order_by(Incident.started_at)))


def test_every_probe_is_stored_as_a_result(record, target, clock):
    record(outcome(target, State.UP, previous=State.UNKNOWN, successes=1))
    clock.advance(seconds=30)
    record(outcome(target, State.DEGRADED, previous=State.UP, error="timeout", failures=1))

    results = list(db.session.scalars(select(CheckResult).order_by(CheckResult.checked_at)))
    assert [(r.ok, r.error) for r in results] == [(True, None), (False, "timeout")]
    assert results[0].latency_ms == 12.5
    assert results[0].status_code == 200


def test_the_current_health_is_stored_once_per_target(record, target, clock):
    record(outcome(target, State.UP, previous=State.UNKNOWN, successes=1))
    clock.advance(seconds=30)
    record(outcome(target, State.UP, successes=2))

    health = db.session.get(TargetHealth, target.id)
    assert count(TargetHealth) == 1
    assert (health.state, health.failures, health.successes) == ("up", 0, 2)


def test_state_since_moves_only_when_the_state_changes(record, target, clock):
    record(outcome(target, State.UP, previous=State.UNKNOWN, successes=1))
    clock.advance(minutes=5)
    record(outcome(target, State.UP, successes=2))
    assert db.session.get(TargetHealth, target.id).state_since.replace(tzinfo=UTC) == T0

    clock.advance(minutes=5)
    record(outcome(target, State.DEGRADED, previous=State.UP, error="timeout", failures=1))

    health = db.session.get(TargetHealth, target.id)
    assert health.state_since.replace(tzinfo=UTC) == T0 + timedelta(minutes=10)
    assert health.updated_at.replace(tzinfo=UTC) == T0 + timedelta(minutes=10)


def test_going_down_opens_exactly_one_incident(record, target, clock):
    record(outcome(target, State.DOWN, previous=State.DEGRADED, error="timeout", failures=3))
    clock.advance(seconds=30)
    record(outcome(target, State.DOWN, error="timeout", failures=4))

    (incident,) = incidents()
    assert incident.ended_at is None
    assert incident.reason == "timeout"
    assert incident.started_at.replace(tzinfo=UTC) == T0


def test_recovering_closes_the_incident_and_a_new_outage_opens_another(record, target, clock):
    record(outcome(target, State.DOWN, previous=State.DEGRADED, error="timeout", failures=3))
    clock.advance(minutes=3)
    record(outcome(target, State.UP, previous=State.DOWN, successes=2))
    clock.advance(minutes=7)
    record(outcome(target, State.DOWN, previous=State.DEGRADED, error="boom", failures=3))

    first, second = incidents()
    assert first.ended_at.replace(tzinfo=UTC) == T0 + timedelta(minutes=3)
    assert second.ended_at is None
    assert second.reason == "boom"


def test_a_degraded_target_has_no_incident(record, target):
    record(outcome(target, State.DEGRADED, previous=State.UP, error="timeout", failures=1))

    assert incidents() == []


def test_a_missed_transition_is_repaired_by_the_next_result(record, target):
    """If the write that should have opened the incident was lost, the next DOWN result fixes it."""
    record(outcome(target, State.DOWN, error="timeout", failures=5))  # note: no transition to DOWN

    (incident,) = incidents()
    assert incident.ended_at is None


def test_a_long_error_is_cut_to_what_the_column_holds(record, target):
    record(outcome(target, State.DEGRADED, previous=State.UP, error="x" * 500, failures=1))

    assert len(db.session.scalars(select(CheckResult.error)).one()) == 200


def test_a_result_for_a_deleted_target_is_dropped_quietly(record, target, caplog):
    target_service.delete_target(target.id)

    record(outcome(target, State.UP, previous=State.UNKNOWN, successes=1))

    assert (count(CheckResult), count(TargetHealth), count(Incident)) == (0, 0, 0)
    assert "no longer exists" in caplog.text


def test_load_health_gives_back_what_was_stored(tables, record, target):
    record(outcome(target, State.DOWN, previous=State.DEGRADED, error="timeout", failures=3))

    assert load_health(tables) == {target.id: Health(state=State.DOWN, failures=3, successes=0)}
