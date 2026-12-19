import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.checker.probe import ProbeResult, ProbeTarget
from app.checker.runner import Scheduler, log_outcome, run
from app.checker.state import Health, Policy, State

POLICY = Policy(failure_threshold=3, recovery_threshold=2)
OK = ProbeResult(ok=True, status_code=200, latency_ms=5.0, error=None)
FAIL = ProbeResult(ok=False, status_code=503, latency_ms=5.0, error="expected status 200, got 503")


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_target(name="a", interval=30) -> ProbeTarget:
    return ProbeTarget(
        id=uuid.uuid5(uuid.NAMESPACE_DNS, name),
        name=name,
        url=f"http://{name}.test/health",
        interval_seconds=interval,
        timeout_seconds=5,
        expected_status=200,
    )


@pytest.fixture
def executor():
    with ThreadPoolExecutor(max_workers=4) as pool:
        yield pool


@pytest.fixture
def clock():
    return FakeClock()


def scheduler_with(probe_fn, executor, clock) -> Scheduler:
    return Scheduler(probe_fn=probe_fn, policy=POLICY, executor=executor, clock=clock)


def test_a_new_target_is_probed_on_the_first_tick(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)

    outcomes = scheduler.tick([make_target()])

    assert len(outcomes) == 1
    assert outcomes[0].transition.health.state is State.UP
    assert outcomes[0].transition.changed


def test_a_target_is_not_probed_again_before_its_interval(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    target = make_target(interval=30)

    assert len(scheduler.tick([target])) == 1
    clock.advance(29)
    assert scheduler.tick([target]) == []
    clock.advance(1)
    assert len(scheduler.tick([target])) == 1


def test_every_target_follows_its_own_interval(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    fast, slow = make_target("fast", interval=10), make_target("slow", interval=60)

    scheduler.tick([fast, slow])
    clock.advance(10)

    names = [o.target.name for o in scheduler.tick([fast, slow])]
    assert names == ["fast"]


def test_health_builds_up_across_ticks(executor, clock):
    results = iter([OK, FAIL, FAIL, FAIL])
    scheduler = scheduler_with(lambda target: next(results), executor, clock)
    target = make_target(interval=10)
    states = []

    for _ in range(4):
        (outcome,) = scheduler.tick([target])
        states.append(outcome.transition.health.state)
        clock.advance(10)

    assert states == [State.UP, State.DEGRADED, State.DEGRADED, State.DOWN]


def test_targets_that_disappear_are_forgotten(executor, clock):
    scheduler = scheduler_with(lambda target: FAIL, executor, clock)
    target = make_target(interval=10)
    for _ in range(3):
        scheduler.tick([target])
        clock.advance(10)
    assert scheduler.health_of(target.id).state is State.DOWN

    scheduler.tick([])  # deleted or disabled for a while

    assert scheduler.health_of(target.id).state is State.UNKNOWN
    assert len(scheduler.tick([target])) == 1  # and it is probed right away when it returns


def test_due_targets_are_probed_at_the_same_time(executor, clock):
    meeting = threading.Barrier(2, timeout=2)

    def probe_fn(target):
        meeting.wait()  # only passes if the other probe is running right now
        return OK

    scheduler = scheduler_with(probe_fn, executor, clock)

    outcomes = scheduler.tick([make_target("a"), make_target("b")])

    assert len(outcomes) == 2


def test_a_crashing_probe_becomes_a_failure_and_others_still_run(executor, clock, caplog):
    def probe_fn(target):
        if target.name == "bad":
            raise RuntimeError("bug in the probe")
        return OK

    scheduler = scheduler_with(probe_fn, executor, clock)

    with caplog.at_level(logging.ERROR):
        outcomes = {
            o.target.name: o for o in scheduler.tick([make_target("bad"), make_target("good")])
        }

    assert not outcomes["bad"].result.ok
    assert outcomes["bad"].result.error == "probe_crashed"
    assert outcomes["good"].result.ok
    assert "bug in the probe" in caplog.text


# --- the loop around the scheduler ---------------------------------------------------------


def test_run_ticks_and_reports_until_asked_to_stop(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    stop = threading.Event()
    calls = []
    reported = []

    def load_targets():
        calls.append(1)
        if len(calls) == 3:
            stop.set()
        return [make_target()]

    run(scheduler, load_targets, reported.append, stop, tick_seconds=0)

    assert len(calls) == 3
    assert len(reported) == 1  # one probe: the interval never passed, the clock is fake


def test_once_does_a_single_pass_without_waiting(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    calls = []
    reported = []

    def load_targets():
        calls.append(1)
        return [make_target()]

    # tick_seconds=60 would hang the test if run() waited after the pass
    run(scheduler, load_targets, reported.append, threading.Event(), tick_seconds=60, once=True)

    assert len(calls) == 1
    assert len(reported) == 1


def test_a_failing_load_does_not_kill_the_loop(executor, clock, caplog):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    stop = threading.Event()
    calls = []
    reported = []

    def load_targets():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is down")
        stop.set()
        return [make_target()]

    with caplog.at_level(logging.ERROR):
        run(scheduler, load_targets, reported.append, stop, tick_seconds=0)

    assert len(calls) == 2
    assert len(reported) == 1
    assert "database is down" in caplog.text


def test_run_stops_quickly_even_in_the_middle_of_a_long_wait(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    stop = threading.Event()
    finished = threading.Event()

    def in_background():
        run(scheduler, list, lambda outcome: None, stop, tick_seconds=60)
        finished.set()

    thread = threading.Thread(target=in_background)
    thread.start()
    stop.set()

    assert finished.wait(timeout=2), "run() did not notice the stop signal"
    thread.join()


def test_a_failing_load_does_not_make_the_scheduler_forget_what_it_knows(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    target = make_target()
    scheduler.tick([target])
    stop = threading.Event()

    def load_targets():
        stop.set()
        raise RuntimeError("database is down")

    run(scheduler, load_targets, lambda outcome: None, stop, tick_seconds=0)

    assert scheduler.health_of(target.id).state is State.UP


def test_restored_health_is_where_the_scheduler_carries_on(executor, clock):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    target = make_target(interval=10)
    scheduler.restore({target.id: Health(state=State.DOWN, failures=4)})

    (first,) = scheduler.tick([target])
    clock.advance(10)
    (second,) = scheduler.tick([target])

    # it was down before the restart, so one success is not enough to trust it again
    assert first.transition.health.state is State.DOWN
    assert second.transition.health.state is State.UP


def test_a_failing_report_does_not_stop_the_loop_or_the_other_reports(executor, clock, caplog):
    scheduler = scheduler_with(lambda target: OK, executor, clock)
    seen = []

    def report(outcome):
        seen.append(outcome.target.name)
        if outcome.target.name == "a":
            raise RuntimeError("cannot write to the database")

    with caplog.at_level(logging.ERROR):
        run(
            scheduler,
            lambda: [make_target("a"), make_target("b")],
            report,
            threading.Event(),
            tick_seconds=60,
            once=True,
        )

    assert seen == ["a", "b"]
    assert "cannot write to the database" in caplog.text


# --- what gets logged ----------------------------------------------------------------------


def outcome_after(results, executor, clock):
    scheduler = scheduler_with(lambda target: next(results), executor, clock)
    target = make_target(interval=10)
    outcome = None
    for _ in range(3):
        (outcome,) = scheduler.tick([target])
        clock.advance(10)
    return outcome


def test_going_down_is_logged_as_a_warning(executor, clock, caplog):
    outcome = outcome_after(iter([FAIL, FAIL, FAIL]), executor, clock)

    with caplog.at_level(logging.DEBUG, logger="app.checker"):
        log_outcome(outcome)

    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert "target=a" in record.message
    assert "from=degraded to=down" in record.message


def test_an_unchanged_state_is_only_a_debug_line(executor, clock, caplog):
    outcome = outcome_after(iter([OK, OK, OK]), executor, clock)

    with caplog.at_level(logging.DEBUG, logger="app.checker"):
        log_outcome(outcome)

    (record,) = caplog.records
    assert record.levelno == logging.DEBUG
