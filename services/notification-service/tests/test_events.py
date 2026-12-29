import json
import uuid
from datetime import UTC, datetime

import pytest

from app.events import InvalidEventError, StateChange, UnsupportedEventError, parse_entry

EVENT_ID = "fa023ba5-6b95-4008-9916-4cdbbc737d87"
TARGET_ID = "4d983c20-3dc9-4542-8e7a-c3eea5fa4469"


def payload(**changes):
    values = {
        "target_id": TARGET_ID,
        "target_name": "demo",
        "from": "up",
        "to": "down",
        "at": "2026-12-26T07:22:12.805002+00:00",
        "reason": "timeout",
    }
    return values | changes


def entry(payload_value=None, **fields):
    """A stream entry the way Redis gives it to us: bytes for names and values."""
    values = {
        "event_id": EVENT_ID,
        "type": "target.state_changed",
        "payload": json.dumps(payload() if payload_value is None else payload_value),
    }
    values.update(fields)
    return {k.encode(): v.encode() for k, v in values.items() if v is not None}


def test_a_good_entry_becomes_a_state_change():
    change = parse_entry(entry())
    assert change == StateChange(
        event_id=uuid.UUID(EVENT_ID),
        target_id=uuid.UUID(TARGET_ID),
        target_name="demo",
        previous="up",
        state="down",
        at=datetime(2026, 12, 26, 7, 22, 12, 805002, tzinfo=UTC),
        reason="timeout",
    )


def test_text_keys_work_too():
    fields = {k.decode(): v.decode() for k, v in entry().items()}
    assert parse_entry(fields).target_name == "demo"


def test_a_recovery_has_no_reason():
    assert parse_entry(entry(payload(reason=None, **{"from": "down", "to": "up"}))).reason is None


def test_an_event_of_another_type_is_unsupported_not_broken():
    with pytest.raises(UnsupportedEventError, match="target.deleted"):
        parse_entry(entry(type="target.deleted"))


@pytest.mark.parametrize("missing", ["event_id", "type", "payload"])
def test_a_missing_field_is_invalid(missing):
    with pytest.raises(InvalidEventError, match=missing):
        parse_entry(entry(**{missing: None}))


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        "[1, 2]",
        '"text"',
        "null",
        "{" + '"a":' * 10,  # cut off
    ],
)
def test_a_payload_that_is_not_a_json_object_is_invalid(bad):
    with pytest.raises(InvalidEventError, match="payload"):
        parse_entry(entry(payload=bad))


def test_a_huge_payload_is_refused_before_it_is_parsed():
    huge = json.dumps(payload(reason="x" * 20000))
    with pytest.raises(InvalidEventError, match="too big"):
        parse_entry(entry(payload=huge))


@pytest.mark.parametrize("bad", ["", "abc", "1234", EVENT_ID + "0"])
def test_a_bad_event_id_is_invalid(bad):
    with pytest.raises(InvalidEventError, match="event_id"):
        parse_entry(entry(event_id=bad))


@pytest.mark.parametrize(
    "changes",
    [
        {"target_id": "nope"},
        {"target_name": ""},
        {"target_name": 5},
        {"target_name": "x" * 101},
        {"from": "sleepy"},
        {"to": "sleepy"},
        {"to": None},
        {"at": "yesterday"},
        {"at": "2026-12-26T07:22:12"},  # no time zone: we cannot tell when that was
        {"at": 5},
        {"reason": 5},
        {"reason": "x" * 201},
    ],
)
def test_a_bad_field_in_the_payload_is_invalid(changes):
    with pytest.raises(InvalidEventError):
        parse_entry(entry(payload(**changes)))


def test_a_missing_payload_key_is_invalid():
    broken = payload()
    del broken["to"]
    with pytest.raises(InvalidEventError, match="to"):
        parse_entry(entry(broken))


def test_the_event_id_is_normalised():
    upper = EVENT_ID.upper()
    assert parse_entry(entry(event_id=upper)).event_id == uuid.UUID(EVENT_ID)


def test_the_time_is_always_utc():
    change = parse_entry(entry(payload(at="2026-12-26T10:52:12+03:30")))
    assert change.at == datetime(2026, 12, 26, 7, 22, 12, tzinfo=UTC)
    assert change.at.utcoffset().total_seconds() == 0
