import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import OutboxEvent

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def event(**kwargs) -> OutboxEvent:
    values = {
        "event_type": "target.state_changed",
        "payload": {"to": "down"},
        "created_at": NOW,
    }
    return OutboxEvent(**(values | kwargs))


def test_an_event_can_be_stored_and_read_back(tables):
    db.session.add(event(payload={"to": "down", "target": {"name": "ssrf-ü"}}))
    db.session.commit()
    db.session.expire_all()
    stored = db.session.scalars(select(OutboxEvent)).one()
    assert stored.event_type == "target.state_changed"
    assert stored.payload == {"to": "down", "target": {"name": "ssrf-ü"}}
    assert stored.created_at.replace(tzinfo=UTC) == NOW
    assert stored.published_at is None


def test_every_event_gets_its_own_event_id(tables):
    db.session.add_all([event(), event()])
    db.session.commit()
    ids = [e.event_id for e in db.session.scalars(select(OutboxEvent))]
    assert len(set(ids)) == 2
    assert all(isinstance(i, uuid.UUID) for i in ids)


def test_the_sequence_number_grows_with_every_event(tables):
    first, second = event(), event()
    db.session.add(first)
    db.session.commit()
    db.session.add(second)
    db.session.commit()
    assert second.seq > first.seq


def test_an_event_id_cannot_be_used_twice(tables):
    same = uuid.uuid4()
    db.session.add(event(event_id=same))
    db.session.commit()
    db.session.add(event(event_id=same))
    with pytest.raises(IntegrityError):
        db.session.commit()


def test_an_event_needs_a_type_a_payload_and_a_time(tables):
    for missing in ("event_type", "payload", "created_at"):
        db.session.add(event(**{missing: None}))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_publishing_is_recorded_with_a_time(tables):
    row = event()
    db.session.add(row)
    db.session.commit()
    row.published_at = NOW + timedelta(seconds=2)
    db.session.commit()
    db.session.expire_all()
    stored = db.session.scalars(select(OutboxEvent)).one()
    assert stored.published_at.replace(tzinfo=UTC) == NOW + timedelta(seconds=2)
