"""The whole path with real systems: checker result -> database -> relay -> Redis Stream."""

import json
import threading
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.checker.probe import ProbeResult, ProbeTarget
from app.checker.recorder import make_recorder
from app.checker.runner import CheckOutcome
from app.checker.state import Health, State, Transition
from app.extensions import db
from app.models import OutboxEvent
from app.outbox.relay import relay_once
from app.outbox.stream import RedisStreamPublisher, make_redis
from app.services import target_service
from app.views.target import TargetCreate

T0 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def test_a_state_change_reaches_the_stream(tables, redis_url, stream):
    row = target_service.create_target(TargetCreate(name="sample", url="http://sample.test/h"))
    target = ProbeTarget(row.id, row.name, row.url, 30, 5, 200)
    outcome = CheckOutcome(
        target=target,
        result=ProbeResult(ok=False, status_code=None, latency_ms=1.0, error="timeout"),
        transition=Transition(Health(State.DOWN, failures=3), previous=State.DEGRADED),
    )
    make_recorder(tables, now=lambda: T0)(outcome)
    client = make_redis(redis_url)
    publisher = RedisStreamPublisher(client, stream, maxlen=1000)
    assert relay_once(tables, publisher, batch_size=10) == 1
    ((_, fields),) = client.xrange(stream)
    payload = json.loads(fields[b"payload"])
    assert fields[b"type"] == b"target.state_changed"
    assert (payload["target_name"], payload["from"], payload["to"]) == (
        "sample",
        "unknown",
        "down",
    )
    assert payload["reason"] == "timeout"
    db.session.expire_all()
    assert db.session.scalars(select(OutboxEvent)).one().published_at is not None


def test_redis_down_then_up_loses_nothing(tables, redis_url, stream):
    db.session.add_all(
        OutboxEvent(event_type="t", payload={"n": n}, created_at=T0) for n in range(3)
    )
    db.session.commit()
    down = RedisStreamPublisher(make_redis("redis://127.0.0.1:1/0"), stream, maxlen=1000)
    assert relay_once(tables, down, batch_size=10) == 0
    up = RedisStreamPublisher(make_redis(redis_url), stream, maxlen=1000)
    assert relay_once(tables, up, batch_size=10) == 3
    entries = make_redis(redis_url).xrange(stream)
    assert [json.loads(f[b"payload"])["n"] for _, f in entries] == [0, 1, 2]


def test_two_relays_at_once_send_every_event_once_and_in_order(tables, redis_url, stream):
    if db.engine.dialect.name != "postgresql":
        pytest.skip("needs a real Postgres (row locks); set TEST_DATABASE_URL")
    db.session.add_all(
        OutboxEvent(event_type="t", payload={"n": n}, created_at=T0) for n in range(20)
    )
    db.session.commit()
    sent: list[int] = []

    class SlowPublisher:
        def publish(self, event):
            time.sleep(0.02)  # long enough for the other relay to arrive and have to wait
            sent.append(event.payload["n"])

    def work():
        relay_once(tables, SlowPublisher(), batch_size=5)
        relay_once(tables, SlowPublisher(), batch_size=5)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sent == list(range(20))
