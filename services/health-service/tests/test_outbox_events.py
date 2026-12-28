import json
import uuid
from datetime import UTC, datetime

from app.outbox.events import STATE_CHANGED, state_changed

AT = datetime(2026, 12, 25, 12, 0, 5, tzinfo=UTC)
ID = uuid.UUID("3f2b8c1e-5d4a-4f6b-9a7c-1e2d3c4b5a69")


def build(**kwargs):
    values = {
        "target_id": ID,
        "target_name": "sample",
        "previous": "up",
        "state": "down",
        "at": AT,
        "reason": "timeout",
    }
    return state_changed(**(values | kwargs))


def test_the_event_says_what_changed_for_whom_and_when():
    event = build()
    assert event.event_type == STATE_CHANGED == "target.state_changed"
    assert event.created_at == AT
    assert event.payload == {
        "target_id": "3f2b8c1e-5d4a-4f6b-9a7c-1e2d3c4b5a69",
        "target_name": "sample",
        "from": "up",
        "to": "down",
        "at": "2026-12-25T12:00:05+00:00",
        "reason": "timeout",
    }


def test_a_recovery_has_no_reason():
    assert build(previous="down", state="up", reason=None).payload["reason"] is None


def test_the_payload_is_plain_json():
    # It is stored as JSON and sent as text: no UUID, datetime or enum objects may hide inside.
    payload = build().payload
    assert json.loads(json.dumps(payload)) == payload


def test_the_time_is_always_utc_even_when_given_in_another_zone():
    from datetime import timedelta, timezone

    tehran = timezone(timedelta(hours=3, minutes=30))
    event = build(at=AT.astimezone(tehran))
    assert event.payload["at"] == "2026-12-25T12:00:05+00:00"
