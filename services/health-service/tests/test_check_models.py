import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import CheckResult, Incident, Target, TargetHealth

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


@pytest.fixture
def target(tables):
    target = Target(name="sample", url="http://sample.test/health")
    db.session.add(target)
    db.session.commit()
    return target


def count(model) -> int:
    return db.session.scalar(select(func.count()).select_from(model))


def test_a_check_result_can_be_stored(target):
    db.session.add(
        CheckResult(
            target_id=target.id,
            checked_at=NOW,
            ok=False,
            status_code=503,
            latency_ms=12.5,
            error="expected status 200, got 503",
        )
    )
    db.session.commit()

    result = db.session.scalars(select(CheckResult)).one()
    assert (result.ok, result.status_code, result.latency_ms) == (False, 503, 12.5)
    assert isinstance(result.id, uuid.UUID)


def test_a_result_without_a_response_has_no_status_code(target):
    db.session.add(
        CheckResult(target_id=target.id, checked_at=NOW, ok=False, latency_ms=1.0, error="timeout")
    )
    db.session.commit()

    assert db.session.scalars(select(CheckResult)).one().status_code is None


def test_health_starts_with_zero_counters_from_the_database_itself(target):
    db.session.add(TargetHealth(target_id=target.id, state="up", state_since=NOW, updated_at=NOW))
    db.session.commit()
    db.session.expire_all()

    health = db.session.get(TargetHealth, target.id)
    assert (health.failures, health.successes) == (0, 0)


def test_health_rejects_an_unknown_state(target):
    db.session.add(
        TargetHealth(target_id=target.id, state="sleepy", state_since=NOW, updated_at=NOW)
    )

    with pytest.raises(IntegrityError):
        db.session.commit()


def test_a_target_can_have_only_one_open_incident(target):
    db.session.add(Incident(target_id=target.id, started_at=NOW))
    db.session.commit()

    db.session.add(Incident(target_id=target.id, started_at=NOW + timedelta(minutes=1)))

    with pytest.raises(IntegrityError):
        db.session.commit()


def test_a_target_can_have_many_closed_incidents(target):
    for hours in (0, 1, 2):
        start = NOW + timedelta(hours=hours)
        db.session.add(
            Incident(target_id=target.id, started_at=start, ended_at=start + timedelta(minutes=5))
        )
    db.session.add(Incident(target_id=target.id, started_at=NOW + timedelta(hours=3)))
    db.session.commit()

    assert count(Incident) == 4


def test_deleting_a_target_deletes_everything_that_belongs_to_it(target):
    db.session.add_all(
        [
            CheckResult(target_id=target.id, checked_at=NOW, ok=True, latency_ms=1.0),
            TargetHealth(target_id=target.id, state="up", state_since=NOW, updated_at=NOW),
            Incident(target_id=target.id, started_at=NOW),
        ]
    )
    db.session.commit()

    db.session.delete(target)
    db.session.commit()

    assert (count(CheckResult), count(TargetHealth), count(Incident)) == (0, 0, 0)


def test_a_result_for_a_missing_target_is_rejected(tables):
    db.session.add(CheckResult(target_id=uuid.uuid4(), checked_at=NOW, ok=True, latency_ms=1.0))

    with pytest.raises(IntegrityError):
        db.session.commit()
