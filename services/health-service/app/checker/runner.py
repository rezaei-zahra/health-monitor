"""Decide which targets are due, probe them in parallel, and keep their health up to date."""

import logging
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import Executor
from dataclasses import dataclass

from app.checker.probe import ProbeResult, ProbeTarget
from app.checker.state import Health, Policy, State, Transition, advance

logger = logging.getLogger("app.checker")


@dataclass(frozen=True)
class CheckOutcome:
    target: ProbeTarget
    result: ProbeResult
    transition: Transition


class Scheduler:
    """Holds, in memory, the health and the next due time of every target.

    Everything that touches the outside world (the probe, the threads, the clock) is
    passed in, so tests can replace each of them.
    """

    def __init__(
        self,
        probe_fn: Callable[[ProbeTarget], ProbeResult],
        policy: Policy,
        executor: Executor,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._probe_fn = probe_fn
        self._policy = policy
        self._executor = executor
        self._clock = clock
        self._health: dict[uuid.UUID, Health] = {}
        self._next_due: dict[uuid.UUID, float] = {}

    def restore(self, health: Mapping[uuid.UUID, Health]) -> None:
        """Start from the health an earlier run stored. Restored targets are probed at once."""
        self._health.update(health)

    def health_of(self, target_id: uuid.UUID) -> Health:
        return self._health.get(target_id, Health())

    def tick(self, targets: list[ProbeTarget]) -> list[CheckOutcome]:
        """Probe every target that is due and return what happened."""
        now = self._clock()

        present = {target.id for target in targets}
        for gone in set(self._health) - present:
            del self._health[gone]
            self._next_due.pop(gone, None)

        due = [target for target in targets if self._next_due.get(target.id, now) <= now]
        if not due:
            return []

        results = self._executor.map(self._safe_probe, due)

        outcomes = []
        for target, result in zip(due, results, strict=True):
            transition = advance(self.health_of(target.id), result.ok, self._policy)
            self._health[target.id] = transition.health
            self._next_due[target.id] = now + target.interval_seconds
            outcomes.append(CheckOutcome(target=target, result=result, transition=transition))
        return outcomes

    def _safe_probe(self, target: ProbeTarget) -> ProbeResult:
        """A bug in one probe must not stop the others (or the whole checker)."""
        try:
            return self._probe_fn(target)
        except Exception:
            logger.exception("probe crashed for target=%s", target.name)
            return ProbeResult(ok=False, status_code=None, latency_ms=0.0, error="probe_crashed")


def log_outcome(outcome: CheckOutcome) -> None:
    """Write one probe result to the log (stdout): quiet normally, loud when the state changes."""
    transition = outcome.transition
    detail = (
        f"target={outcome.target.name} ok={outcome.result.ok} "
        f"latency_ms={outcome.result.latency_ms:.0f} error={outcome.result.error}"
    )
    if not transition.changed:
        logger.debug("probe %s", detail)
        return

    worse = transition.health.state in (State.DEGRADED, State.DOWN)
    logger.log(
        logging.WARNING if worse else logging.INFO,
        "state_change %s from=%s to=%s",
        detail,
        transition.previous.value,
        transition.health.state.value,
    )


def run(
    scheduler: Scheduler,
    load_targets: Callable[[], list[ProbeTarget]],
    report: Callable[[CheckOutcome], None],
    stop: threading.Event,
    tick_seconds: float,
    once: bool = False,
) -> None:
    """The checker's main loop. Returns when `stop` is set (or after one pass if `once`)."""
    while not stop.is_set():
        try:
            targets = load_targets()
        except Exception:
            # Do NOT tick with an empty list: the scheduler would forget every target.
            logger.exception("could not load targets, will try again")
        else:
            for outcome in scheduler.tick(targets):
                try:
                    report(outcome)
                except Exception:
                    # One result we could not store must not hide the others or stop the loop.
                    logger.exception(
                        "could not report the result of target=%s", outcome.target.name
                    )
        if once:
            return
        # Waiting on the event (not time.sleep) lets a stop signal interrupt the wait at once.
        stop.wait(tick_seconds)
