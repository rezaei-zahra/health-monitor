import threading
import time

import pytest
import redis
from tests.support import (
    FakeChannel,
    add_event,
    dead_letters,
    make_config,
    pending,
    permanent,
    temporary,
)

from app.consumer import Consumer


@pytest.fixture
def config(names, redis_url):
    return make_config(names, redis_url)


@pytest.fixture
def consumer(client, config):
    channel = FakeChannel()
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    consumer.channel = channel
    return consumer


def settle(consumer, rounds=1):
    """Run poll a few times, waiting long enough for retries to become due."""
    handled = 0
    for _ in range(rounds):
        handled += consumer.poll()
        time.sleep(0.08)
    return handled


# --- the group ---------------------------------------------------------------------------------
def test_setup_can_run_twice(client, config):
    consumer = Consumer(client, config, [FakeChannel()])
    consumer.setup()
    consumer.setup()  # a restart must not fail because the group already exists
    assert len(client.xinfo_groups(config.events_stream)) == 1


def test_events_that_were_there_before_the_group_are_still_read(client, config):
    add_event(client, config.events_stream)  # written while nobody was listening
    channel = FakeChannel()
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    consumer.poll()
    assert channel.sent == ["[DOWN] demo"]


# --- the normal path ---------------------------------------------------------------------------
def test_a_down_event_is_sent_once_to_every_channel_and_acknowledged(client, config):
    email, telegram = FakeChannel("email"), FakeChannel("telegram")
    consumer = Consumer(client, config, [email, telegram])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()
    assert email.sent == telegram.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0


def test_a_recovery_is_sent_too(client, config, consumer):
    add_event(client, config.events_stream, to="up", previous="down")
    consumer.poll()
    assert consumer.channel.sent == ["[RECOVERED] demo"]


def test_an_event_that_needs_no_message_is_acknowledged_without_sending(client, config, consumer):
    add_event(client, config.events_stream, to="up", previous="unknown")
    consumer.poll()
    assert consumer.channel.sent == []
    assert pending(client, config) == 0


def test_events_are_handled_in_the_order_they_arrived(client, config, consumer):
    for name in ("a", "b", "c"):
        add_event(client, config.events_stream, name=name)
    consumer.poll()
    assert consumer.channel.sent == ["[DOWN] a", "[DOWN] b", "[DOWN] c"]


def test_poll_says_how_many_entries_it_handled(client, config, consumer):
    for _ in range(3):
        add_event(client, config.events_stream)
    assert consumer.poll() == 3
    assert consumer.poll() == 0


def test_a_unit_of_work_is_at_most_batch_size_entries(client, config):
    import dataclasses

    consumer = Consumer(client, dataclasses.replace(config, batch_size=2), [FakeChannel()])
    consumer.setup()
    for _ in range(5):
        add_event(client, config.events_stream)
    assert consumer.poll() == 2


# --- the same event twice ----------------------------------------------------------------------
def test_the_same_event_twice_is_one_message(client, config, consumer):
    """The relay delivers at least once, so duplicates are normal. We recognise them."""
    _, event_id = add_event(client, config.events_stream)
    add_event(client, config.events_stream, event_id=event_id)
    consumer.poll()
    assert consumer.channel.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0


def test_the_memory_of_sent_messages_expires(client, config, consumer):
    _, event_id = add_event(client, config.events_stream)
    consumer.poll()
    ttl = client.ttl(f"{config.consumer_group}:notified:{event_id}:fake")
    assert 0 < ttl <= config.dedup_ttl_seconds


def test_a_duplicate_is_still_acknowledged_after_the_memory_was_used(client, config, consumer):
    _, event_id = add_event(client, config.events_stream)
    consumer.poll()
    add_event(client, config.events_stream, event_id=event_id)
    assert consumer.poll() == 1
    assert pending(client, config) == 0


# --- trouble with a channel --------------------------------------------------------------------
def test_a_temporary_failure_leaves_the_entry_waiting(client, config):
    channel = FakeChannel(outcomes=[temporary()])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()
    assert channel.sent == []
    assert pending(client, config) == 1


def test_a_waiting_entry_is_tried_again_after_the_retry_time(client, config):
    channel = FakeChannel(outcomes=[temporary(), temporary()])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()  # attempt 1 fails
    consumer.poll()  # too early: not due yet
    assert len(channel.outcomes) == 1  # the second failure is still waiting: nothing was tried
    time.sleep(0.08)
    consumer.poll()  # attempt 2 fails
    time.sleep(0.08)
    consumer.poll()  # attempt 3 works
    assert channel.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0
    assert dead_letters(client, config) == []


def test_a_message_that_worked_on_one_channel_is_not_sent_again_there(client, config):
    email, telegram = FakeChannel("email"), FakeChannel("telegram", outcomes=[temporary()])
    consumer = Consumer(client, config, [email, telegram])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()
    time.sleep(0.08)
    consumer.poll()
    assert email.sent == ["[DOWN] demo"]  # once, not twice
    assert telegram.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0


def test_after_too_many_attempts_the_entry_goes_to_the_dead_letter_stream(client, config):
    channel = FakeChannel(outcomes=[temporary()] * 10)
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    _, event_id = add_event(client, config.events_stream)
    for _ in range(6):
        consumer.poll()
        time.sleep(0.08)
    assert channel.sent == []
    assert pending(client, config) == 0
    (dead,) = dead_letters(client, config)
    assert dead["event_id"] == event_id
    assert "attempts" in dead["dead_reason"]
    assert dead["original_id"]
    assert "payload" in dead  # everything needed to look at it or send it again by hand


def test_exactly_max_attempts_are_made(client, config):
    calls = []

    class Counting(FakeChannel):
        def send(self, message):
            calls.append(1)
            raise temporary()

    consumer = Consumer(client, config, [Counting()])
    consumer.setup()
    add_event(client, config.events_stream)
    for _ in range(8):
        consumer.poll()
        time.sleep(0.08)
    assert len(calls) == config.max_attempts == 3


def test_a_permanent_failure_goes_to_the_dead_letters_at_once(client, config):
    channel = FakeChannel(outcomes=[permanent("chat not found")])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()
    assert pending(client, config) == 0
    (dead,) = dead_letters(client, config)
    assert "chat not found" in dead["dead_reason"]


def test_a_permanent_failure_on_one_channel_does_not_stop_the_other(client, config):
    email, telegram = FakeChannel("email", outcomes=[permanent()]), FakeChannel("telegram")
    consumer = Consumer(client, config, [email, telegram])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()
    assert telegram.sent == ["[DOWN] demo"]


def test_a_channel_that_crashes_is_treated_like_a_busy_one(client, config, caplog):
    channel = FakeChannel(outcomes=[RuntimeError("a bug in a channel")])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    add_event(client, config.events_stream)
    consumer.poll()  # must not raise
    assert pending(client, config) == 1
    assert "a bug in a channel" in caplog.text


# --- broken and unknown entries ---------------------------------------------------------------
def test_a_broken_entry_goes_to_the_dead_letters_and_the_next_one_is_still_handled(
    client, config, consumer
):
    client.xadd(
        config.events_stream,
        {"event_id": "fa023ba5-6b95-4008-9916-4cdbbc737d87", "type": "target.state_changed"},
    )
    add_event(client, config.events_stream)
    consumer.poll()
    assert consumer.channel.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0
    (dead,) = dead_letters(client, config)
    assert "payload" in dead["dead_reason"]


def test_an_unknown_type_is_skipped_quietly(client, config, consumer):
    client.xadd(
        config.events_stream,
        {
            "event_id": "fa023ba5-6b95-4008-9916-4cdbbc737d87",
            "type": "target.deleted",
            "payload": "{}",
        },
    )
    consumer.poll()
    assert pending(client, config) == 0
    assert dead_letters(client, config) == []


# --- a consumer that dies, and several consumers ----------------------------------------------
def test_what_a_dead_consumer_was_holding_is_taken_over_by_another(client, config):
    dying = Consumer(client, config, [FakeChannel()])
    dying.setup()
    add_event(client, config.events_stream)
    # it reads the entry and then "dies": no handling, no acknowledgement
    client.xreadgroup(config.consumer_group, "worker-dead", {config.events_stream: ">"}, count=1)
    assert pending(client, config) == 1
    import dataclasses

    channel = FakeChannel()
    survivor = Consumer(client, dataclasses.replace(config, consumer_name="worker-2"), [channel])
    time.sleep(0.08)
    survivor.poll()
    assert channel.sent == ["[DOWN] demo"]
    assert pending(client, config) == 0


def test_two_consumers_in_a_group_share_the_work_and_nothing_is_sent_twice(client, config):
    import dataclasses

    one, two = FakeChannel(), FakeChannel()
    a = Consumer(client, config, [one])
    b = Consumer(client, dataclasses.replace(config, consumer_name="worker-2", batch_size=3), [two])
    a.setup()
    for n in range(12):
        add_event(client, config.events_stream, name=f"t{n}")
    for _ in range(6):
        a.poll()
        b.poll()
    assert sorted(one.sent + two.sent) == sorted(f"[DOWN] t{n}" for n in range(12))
    assert one.sent and two.sent  # both really did some of the work


def test_an_entry_that_was_trimmed_away_while_waiting_is_given_up_quietly(client, config, caplog):
    channel = FakeChannel(outcomes=[temporary()])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    entry_id, _ = add_event(client, config.events_stream)
    consumer.poll()  # fails, stays pending
    client.xdel(config.events_stream, entry_id)  # what MAXLEN trimming does
    time.sleep(0.08)
    consumer.poll()
    assert pending(client, config) == 0
    assert channel.sent == []


def test_an_entry_trimmed_away_after_its_last_attempt_is_forgotten_not_dead_lettered(
    client, config, caplog
):
    channel = FakeChannel(outcomes=[temporary(), temporary(), temporary()])
    consumer = Consumer(client, config, [channel])
    consumer.setup()
    entry_id, _ = add_event(client, config.events_stream)
    for _attempt in range(3):  # max_attempts is 3 in these tests
        consumer.poll()
        time.sleep(0.08)
    client.xdel(config.events_stream, entry_id)  # trimmed before we could copy it
    consumer.poll()
    assert pending(client, config) == 0
    assert dead_letters(client, config) == []
    assert "trimmed" in caplog.text


def test_an_entry_the_server_reports_without_fields_is_forgotten(client, config, caplog):
    """Redis before 7.0 answers XCLAIM for a trimmed entry with (id, None)."""
    consumer = Consumer(client, config, [FakeChannel()])
    consumer.setup()
    entry_id, _ = add_event(client, config.events_stream)
    client.xreadgroup(config.consumer_group, "ghost", {config.events_stream: ">"})

    class Old:
        """Behaves like a real client, except XCLAIM answers the pre-7.0 way."""

        def __getattr__(self, name):
            return getattr(client, name)

        def xclaim(self, *args, **kwargs):
            return [(entry_id, None)]

    time.sleep(0.08)
    Consumer(Old(), config, [FakeChannel()])._take_over_waiting()
    assert pending(client, config) == 0
    assert "trimmed" in caplog.text


# --- the loop ----------------------------------------------------------------------------------
def run_in_thread(consumer, stop):
    thread = threading.Thread(target=consumer.run, args=(stop,), daemon=True)
    thread.start()
    return thread


def wait_for(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_run_handles_events_that_arrive_while_it_waits_and_stops_when_asked(client, config):
    channel = FakeChannel()
    consumer = Consumer(client, config, [channel])
    stop = threading.Event()
    thread = run_in_thread(consumer, stop)
    add_event(client, config.events_stream, name="late")
    assert wait_for(lambda: channel.sent == ["[DOWN] late"])
    stop.set()
    thread.join(timeout=3)
    assert not thread.is_alive()


def test_run_survives_redis_going_away_and_carries_on(client, config):
    channel = FakeChannel()

    class Flaky(Consumer):
        failures = 2

        def poll(self):
            if Flaky.failures:
                Flaky.failures -= 1
                raise redis.ConnectionError("redis is down")
            return super().poll()

    consumer = Flaky(client, config, [channel])
    stop = threading.Event()
    thread = run_in_thread(consumer, stop)
    add_event(client, config.events_stream, name="after")
    assert wait_for(lambda: channel.sent == ["[DOWN] after"])
    stop.set()
    thread.join(timeout=3)


def test_run_does_not_die_from_a_bug_in_handling_one_round(client, config, caplog):
    channel = FakeChannel()

    class Buggy(Consumer):
        bugs = 1

        def poll(self):
            if Buggy.bugs:
                Buggy.bugs -= 1
                raise ValueError("surprise")
            return super().poll()

    consumer = Buggy(client, config, [channel])
    stop = threading.Event()
    thread = run_in_thread(consumer, stop)
    add_event(client, config.events_stream)
    assert wait_for(lambda: channel.sent == ["[DOWN] demo"])
    stop.set()
    thread.join(timeout=3)
    assert "surprise" in caplog.text


def test_run_creates_the_group_again_when_redis_lost_its_data(client, config, caplog):
    channel = FakeChannel()
    consumer = Consumer(client, config, [channel])
    stop = threading.Event()

    thread = run_in_thread(consumer, stop)

    add_event(client, config.events_stream, name="before")
    assert wait_for(lambda: channel.sent == ["[DOWN] before"])

    # Simulate Redis restarting without its data.
    client.delete(config.events_stream)

    add_event(client, config.events_stream, name="after")

    assert wait_for(
        lambda: channel.sent == ["[DOWN] before", "[DOWN] after"],
        seconds=8,
    )

    stop.set()
    thread.join(timeout=3)
    assert not thread.is_alive()
