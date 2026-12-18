"""The health state machine: pure logic, no Flask, no database, no network.

Because it only turns (old state, new probe outcome) into a new state, it can be tested
in milliseconds and reasoned about on paper.
"""

from dataclasses import dataclass
from enum import StrEnum


class State(StrEnum):
    UNKNOWN = "unknown"  # never probed yet
    UP = "up"
    DEGRADED = "degraded"  # recent failures, but not enough to call it down
    DOWN = "down"


@dataclass(frozen=True)
class Policy:
    """How many probes in a row it takes to change our mind."""

    failure_threshold: int = 3
    recovery_threshold: int = 2

    def __post_init__(self) -> None:
        if self.failure_threshold < 1 or self.recovery_threshold < 1:
            raise ValueError("failure_threshold and recovery_threshold must be at least 1")


@dataclass(frozen=True)
class Health:
    """What we currently believe about one target."""

    state: State = State.UNKNOWN
    failures: int = 0  # consecutive failed probes
    successes: int = 0  # consecutive successful probes


@dataclass(frozen=True)
class Transition:
    health: Health
    previous: State

    @property
    def changed(self) -> bool:
        return self.health.state is not self.previous


def advance(health: Health, ok: bool, policy: Policy) -> Transition:
    """Apply one probe outcome and return the new health. The input is never modified."""
    if ok:
        successes = health.successes + 1
        # A DOWN target must prove itself several times; anything else is up at once.
        if health.state is State.DOWN and successes < policy.recovery_threshold:
            state = State.DOWN
        else:
            state = State.UP
        new = Health(state=state, failures=0, successes=successes)
    else:
        failures = health.failures + 1
        # A failure never improves the state, so a DOWN target stays DOWN.
        if health.state is State.DOWN or failures >= policy.failure_threshold:
            state = State.DOWN
        else:
            state = State.DEGRADED
        new = Health(state=state, failures=failures, successes=0)

    return Transition(health=new, previous=health.state)
