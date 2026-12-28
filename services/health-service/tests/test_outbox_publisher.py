import json
import uuid
from datetime import UTC, datetime

import pytest
import redis

from app.outbox.events import state_changed
from app.outbox.relay import PublishError
from app.outbox.stream import RedisStreamPublisher, make_redis

AT = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def make_event(name="sample"):
    event = state_changed(
        target_id=uuid.uuid4(),
        target_name=name,
        previous="up",
        state="down",
        at=AT,
        reason="x",
    )
    event.event_id = uuid.uuid4()
    return event


class FakeRedis:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def xadd(self, name, fields, **kwargs):
        if self.error:
            raise self.error
        self.calls.append((name, fields, kwargs))


def test_an_event_becomes_one_stream_entry_of_plain_text_fields():
    client = FakeRedis()
    event = make_event()
    RedisStreamPublisher(client, "health-events", maxlen=500).publish(event)
    ((name, fields, kwargs),) = client.calls
    assert name == "health-events"
    assert fields["event_id"] == str(event.event_id)
    assert fields["type"] == "target.state_changed"
    assert json.loads(fields["payload"]) == event.payload
    assert set(fields) == {"event_id", "type", "payload"}
    assert kwargs == {"maxlen": 500, "approximate": True}


def test_a_redis_error_becomes_a_publish_error():
    client = FakeRedis(error=redis.ConnectionError("connection refused"))
    with pytest.raises(PublishError, match="connection refused"):
        RedisStreamPublisher(client, "s", maxlen=10).publish(make_event())


def test_other_errors_are_not_hidden():
    client = FakeRedis(error=KeyError("a bug of ours"))
    with pytest.raises(KeyError):
        RedisStreamPublisher(client, "s", maxlen=10).publish(make_event())


def test_the_client_never_waits_forever():
    kwargs = make_redis("redis://localhost:6379/0").connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] == 5
    assert kwargs["socket_connect_timeout"] == 5


# --- against a real Redis ------------------------------------------------------------------------
def test_entries_arrive_in_order_with_their_fields(redis_url, stream):
    client = make_redis(redis_url)
    publisher = RedisStreamPublisher(client, stream, maxlen=1000)
    events = [make_event(f"t{n}") for n in range(3)]
    for event in events:
        publisher.publish(event)
    entries = client.xrange(stream)
    assert [fields[b"event_id"].decode() for _, fields in entries] == [
        str(e.event_id) for e in events
    ]
    assert json.loads(entries[0][1][b"payload"])["target_name"] == "t0"


def test_the_stream_does_not_grow_without_limit(redis_url, stream):
    client = make_redis(redis_url)
    publisher = RedisStreamPublisher(client, stream, maxlen=100)
    for _ in range(1000):
        publisher.publish(make_event())
    # "approximate" trimming removes whole blocks, so the length is near the limit, not exact
    assert 100 <= client.xlen(stream) < 400


def test_an_unreachable_redis_is_a_publish_error():
    client = make_redis("redis://127.0.0.1:1/0")
    with pytest.raises(PublishError):
        RedisStreamPublisher(client, "s", maxlen=10).publish(make_event())
