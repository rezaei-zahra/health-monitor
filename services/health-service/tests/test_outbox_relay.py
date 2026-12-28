import logging
import threading
from datetime import UTC, timedelta

import pytest
from sqlalchemy import select
from tests.outbox_support import T0, FakePublisher, add_events

from app.extensions import db
from app.models import OutboxEvent
from app.outbox.relay import PublishError, relay_once, run


def rows() -> list[OutboxEvent]:
    db.session.expire_all()
    return list(db.session.scalars(select(OutboxEvent).order_by(OutboxEvent.seq)))


def unpublished() -> list[int]:
    return [r.payload["n"] for r in rows() if r.published_at is None]


def relay(app, publisher, batch=100, now=lambda: T0 + timedelta(seconds=5)):
    return relay_once(app, publisher, batch_size=batch, now=now)


def test_events_are_sent_oldest_first_and_marked_as_published(tables):
    add_events(3)
    publisher = FakePublisher()
    assert relay(tables, publisher) == 3
    assert publisher.sent == [1, 2, 3]
    assert [r.published_at.replace(tzinfo=UTC) for r in rows()] == [T0 + timedelta(seconds=5)] * 3


def test_nothing_to_send_is_fine(tables):
    publisher = FakePublisher()
    assert relay(tables, publisher) == 0
    assert publisher.sent == []


def test_an_event_is_never_sent_twice_once_it_is_published(tables):
    add_events(2)
    publisher = FakePublisher()
    relay(tables, publisher)
    assert relay(tables, publisher) == 0
    assert publisher.sent == [1, 2]


def test_events_that_arrive_later_are_sent_later_in_order(tables):
    add_events(2)
    publisher = FakePublisher()
    relay(tables, publisher)
    add_events(2, start=3)
    relay(tables, publisher)
    assert publisher.sent == [1, 2, 3, 4]


def test_one_batch_is_at_most_batch_size_events(tables):
    add_events(5)
    publisher = FakePublisher()
    assert relay(tables, publisher, batch=2) == 2
    assert publisher.sent == [1, 2]
    assert unpublished() == [3, 4, 5]


def test_when_publishing_fails_the_rest_waits_in_the_table(tables, caplog):
    add_events(4)
    publisher = FakePublisher(fail_on=2)
    with caplog.at_level(logging.WARNING, logger="app.outbox"):
        assert relay(tables, publisher) == 2
    assert publisher.sent == [1, 2]
    assert unpublished() == [3, 4]  # the failed one is not skipped: order is kept
    assert "redis is down" in caplog.text


def test_after_a_failure_the_next_round_carries_on_where_it_stopped(tables):
    add_events(4)
    relay(tables, FakePublisher(fail_on=1))
    publisher = FakePublisher()
    relay(tables, publisher)
    assert publisher.sent == [2, 3, 4]
    assert unpublished() == []


def test_a_crash_after_sending_means_it_is_sent_again_never_lost(tables):
    """At least once: if we cannot record that we sent it, we send it again."""
    add_events(2)
    crashing = FakePublisher(fail_on=1, error=RuntimeError("the process died"))
    with pytest.raises(RuntimeError):
        relay(tables, crashing)
    assert crashing.sent == [1]  # it did go out...
    assert unpublished() == [1, 2]  # ...but we never wrote that down
    again = FakePublisher()
    relay(tables, again)
    assert again.sent == [1, 2]  # so it goes out a second time


# --- the loop ----------------------------------------------------------------------------------
def test_run_once_empties_the_table_even_when_it_takes_several_batches(tables):
    add_events(5)
    publisher = FakePublisher()
    run(tables, publisher, threading.Event(), batch_size=2, poll_seconds=0.01, once=True)
    assert publisher.sent == [1, 2, 3, 4, 5]


def test_run_waits_and_retries_when_publishing_fails(tables):
    add_events(2)
    stop = threading.Event()

    class FailsOnceThenWorks(FakePublisher):
        calls = 0

        def publish(self, event):
            FailsOnceThenWorks.calls += 1
            if FailsOnceThenWorks.calls == 1:
                raise PublishError("down")
            super().publish(event)
            if len(self.sent) == 2:
                stop.set()

    publisher = FailsOnceThenWorks()
    run(tables, publisher, stop, batch_size=10, poll_seconds=0.01)
    assert publisher.sent == [1, 2]


def test_run_survives_an_unexpected_error_and_keeps_going(tables, caplog):
    add_events(1)
    stop = threading.Event()

    class Flaky(FakePublisher):
        calls = 0

        def publish(self, event):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("bug")
            super().publish(event)
            stop.set()

    publisher = Flaky()
    with caplog.at_level(logging.ERROR, logger="app.outbox"):
        run(tables, publisher, stop, batch_size=10, poll_seconds=0.01)
    assert publisher.sent == [1]
    assert "outbox relay failed" in caplog.text


def test_run_stops_when_asked_even_while_waiting(tables):
    stop = threading.Event()
    stop.set()
    run(tables, FakePublisher(), stop, batch_size=10, poll_seconds=60)  # returns at once
