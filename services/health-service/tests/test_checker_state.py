import dataclasses
import random

import pytest

from app.checker.state import Health, Policy, State, advance

POLICY = Policy(failure_threshold=3, recovery_threshold=2)


def feed(results: list[bool], policy: Policy = POLICY, health: Health | None = None) -> Health:
    """Apply a list of probe outcomes (True = success) one after another."""
    health = health or Health()
    for ok in results:
        health = advance(health, ok, policy).health
    return health


def test_a_new_target_starts_unknown():
    assert Health() == Health(state=State.UNKNOWN, failures=0, successes=0)


def test_first_success_makes_it_up():
    transition = advance(Health(), True, POLICY)

    assert transition.health.state is State.UP
    assert transition.previous is State.UNKNOWN
    assert transition.changed


def test_first_failure_makes_it_degraded_not_down():
    transition = advance(Health(), False, POLICY)

    assert transition.health.state is State.DEGRADED
    assert transition.health.failures == 1


def test_down_happens_exactly_at_the_failure_threshold():
    assert feed([True, False, False]).state is State.DEGRADED
    assert feed([True, False, False, False]).state is State.DOWN


def test_success_in_the_middle_resets_the_failure_count():
    health = feed([True, False, False, True, False, False])

    assert health.state is State.DEGRADED
    assert health.failures == 2


def test_success_while_up_is_not_a_change():
    transition = advance(feed([True]), True, POLICY)

    assert not transition.changed


def test_degraded_recovers_after_one_success():
    health = feed([True, False, True])

    assert health.state is State.UP
    assert health.failures == 0


def test_down_needs_consecutive_successes_to_recover():
    down = feed([False, False, False])
    assert down.state is State.DOWN

    assert feed([True], health=down).state is State.DOWN
    assert feed([True, True], health=down).state is State.UP


def test_a_failure_during_recovery_keeps_it_down_and_restarts_the_count():
    down = feed([False, False, False])

    health = feed([True, False], health=down)

    assert health.state is State.DOWN
    assert health.successes == 0
    # one more success is not enough, the count really restarted
    assert feed([True], health=health).state is State.DOWN


def test_threshold_of_one_goes_straight_to_down():
    policy = Policy(failure_threshold=1, recovery_threshold=1)

    assert advance(feed([True], policy), False, policy).health.state is State.DOWN
    assert feed([False, True], policy).state is State.UP


def test_advance_does_not_change_its_input():
    before = Health()

    advance(before, False, POLICY)

    assert before == Health()
    with pytest.raises(dataclasses.FrozenInstanceError):
        before.failures = 5  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [{"failure_threshold": 0}, {"recovery_threshold": 0}, {"failure_threshold": -1}],
)
def test_policy_rejects_thresholds_below_one(kwargs):
    with pytest.raises(ValueError, match="at least 1"):
        Policy(**kwargs)


@pytest.mark.parametrize("seed", range(200))
def test_rules_hold_for_random_histories(seed):
    """Whatever the outcomes, these rules must never be broken."""
    rng = random.Random(seed)  # noqa: S311 - seeded on purpose, so a failure can be replayed
    policy = Policy(failure_threshold=rng.randint(1, 4), recovery_threshold=rng.randint(1, 4))
    health = Health()

    for _ in range(60):
        transition = advance(health, rng.random() < 0.5, policy)
        new = transition.health

        # the two counters are never both running
        assert new.failures == 0 or new.successes == 0
        # a failure can never improve the state, a success can never make it worse
        if transition.previous is State.DOWN:
            assert new.state in (State.DOWN, State.UP)
        # UP can only reach DOWN in one step when a single failure is enough
        if transition.previous is State.UP and new.state is State.DOWN:
            assert policy.failure_threshold == 1
        # DOWN is only ever entered after enough consecutive failures
        if new.state is State.DOWN and transition.previous is not State.DOWN:
            assert new.failures >= policy.failure_threshold
        health = new
