import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models import CheckResult, Incident, TargetHealth
from app.services import status_service as status
from app.services import target_service
from app.services.target_service import TargetNotFoundError
from app.views.target import TargetCreate

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def add_target(name="alpha", **fields):
    return target_service.create_target(
        TargetCreate(name=name, url=f"http://{name}.test/health", **fields)
    )


def add_result(target, minutes_ago, ok=True, latency_ms=10.0, error=None):
    db.session.add(
        CheckResult(
            target_id=target.id,
            checked_at=NOW - timedelta(minutes=minutes_ago),
            ok=ok,
            status_code=200 if ok else 503,
            latency_ms=latency_ms,
            error=error,
        )
    )
    db.session.commit()


def set_health(target, state, minutes_ago=0):
    since = NOW - timedelta(minutes=minutes_ago)
    db.session.add(
        TargetHealth(target_id=target.id, state=state, state_since=since, updated_at=NOW)
    )
    db.session.commit()


def add_incident(target, started_minutes_ago, ended_minutes_ago=None, reason="timeout"):
    db.session.add(
        Incident(
            target_id=target.id,
            started_at=NOW - timedelta(minutes=started_minutes_ago),
            ended_at=None
            if ended_minutes_ago is None
            else NOW - timedelta(minutes=ended_minutes_ago),
            reason=reason,
        )
    )
    db.session.commit()


# --- recent results ------------------------------------------------------------------------


def test_recent_results_come_newest_first_and_respect_the_limit(tables):
    target = add_target()
    for minutes_ago in (30, 10, 20):
        add_result(target, minutes_ago)

    results = status.recent_results(target.id, limit=2)

    assert [NOW - r.checked_at.replace(tzinfo=UTC) for r in results] == [
        timedelta(minutes=10),
        timedelta(minutes=20),
    ]


def test_results_of_another_target_are_not_mixed_in(tables):
    mine, other = add_target("mine"), add_target("other")
    add_result(mine, 1)
    add_result(other, 2)

    assert len(status.recent_results(mine.id, limit=10)) == 1


def test_results_of_a_missing_target_are_a_not_found(tables):
    with pytest.raises(TargetNotFoundError):
        status.recent_results(uuid.uuid4(), limit=10)


# --- status of one target ------------------------------------------------------------------


def test_a_target_nobody_has_probed_yet_is_unknown(tables):
    target = add_target()

    result = status.target_status(target.id, window_hours=24, now=NOW)

    assert result.state == "unknown"
    assert result.state_since is None
    assert result.last_check is None
    assert (result.checks, result.uptime_percent, result.avg_latency_ms) == (0, None, None)
    assert result.open_incident is None


def test_status_summarises_the_window_and_ignores_older_results(tables):
    target = add_target()
    add_result(target, 5, ok=True, latency_ms=10.0)
    add_result(target, 10, ok=True, latency_ms=20.0)
    add_result(target, 15, ok=True, latency_ms=30.0)
    add_result(target, 20, ok=False, latency_ms=40.0, error="timeout")
    add_result(target, 60 * 30, ok=False, latency_ms=999.0)  # 30 hours ago: outside the window
    set_health(target, "degraded", minutes_ago=20)

    result = status.target_status(target.id, window_hours=24, now=NOW)

    assert result.state == "degraded"
    assert result.state_since == NOW - timedelta(minutes=20)
    assert result.checks == 4
    assert result.uptime_percent == 75.0
    assert result.avg_latency_ms == 25.0
    assert result.last_check.checked_at == NOW - timedelta(minutes=5)
    assert result.last_check.ok is True


def test_the_window_can_be_widened(tables):
    target = add_target()
    add_result(target, 60 * 30, ok=False)
    add_result(target, 5, ok=True)

    assert status.target_status(target.id, window_hours=24, now=NOW).checks == 1
    assert status.target_status(target.id, window_hours=48, now=NOW).checks == 2


def test_an_open_incident_is_part_of_the_status_with_its_age(tables):
    target = add_target()
    set_health(target, "down", minutes_ago=15)
    add_incident(target, started_minutes_ago=15)

    result = status.target_status(target.id, window_hours=24, now=NOW)

    assert result.open_incident.ended_at is None
    assert result.open_incident.duration_seconds == 15 * 60
    assert result.open_incident.reason == "timeout"


def test_status_of_a_missing_target_is_a_not_found(tables):
    with pytest.raises(TargetNotFoundError):
        status.target_status(uuid.uuid4(), window_hours=24, now=NOW)


# --- incidents -----------------------------------------------------------------------------


def test_incidents_can_be_filtered_by_open_and_closed(tables):
    target = add_target()
    add_incident(target, started_minutes_ago=100, ended_minutes_ago=90)
    add_incident(target, started_minutes_ago=10)

    assert len(status.list_incidents("all", None, 50, now=NOW)) == 2
    (open_one,) = status.list_incidents("open", None, 50, now=NOW)
    (closed_one,) = status.list_incidents("closed", None, 50, now=NOW)
    assert open_one.ended_at is None
    assert closed_one.duration_seconds == 10 * 60


def test_incidents_come_newest_first_and_can_be_limited_or_filtered_by_target(tables):
    a, b = add_target("a"), add_target("b")
    add_incident(a, started_minutes_ago=300, ended_minutes_ago=290)
    add_incident(b, started_minutes_ago=200, ended_minutes_ago=190)
    add_incident(a, started_minutes_ago=100, ended_minutes_ago=90)

    everything = status.list_incidents("all", None, 50, now=NOW)
    assert [i.target_id for i in everything] == [a.id, b.id, a.id]
    assert len(status.list_incidents("all", None, 2, now=NOW)) == 2
    assert [i.target_id for i in status.list_incidents("all", b.id, 50, now=NOW)] == [b.id]


# --- summary -------------------------------------------------------------------------------


def test_summary_counts_enabled_targets_by_state(tables):
    up, down, degraded = add_target("up"), add_target("down"), add_target("degraded")
    add_target("never-probed")
    paused = add_target("paused", enabled=False)
    set_health(up, "up")
    set_health(down, "down")
    set_health(degraded, "degraded")
    set_health(paused, "up")  # a paused target is not counted in any state
    add_incident(down, started_minutes_ago=5)

    result = status.summary(now=NOW)

    assert result.generated_at == NOW
    assert result.targets.model_dump() == {
        "total": 5,
        "disabled": 1,
        "unknown": 1,
        "up": 1,
        "degraded": 1,
        "down": 1,
    }
    assert result.open_incidents == 1


def test_summary_of_an_empty_system_is_all_zeros(tables):
    result = status.summary(now=NOW)

    assert result.targets.total == 0
    assert result.open_incidents == 0
