"""The `flask checker run` command: the checker is its own process (Twelve-Factor, factor 8)."""

import logging
import signal
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import click
import httpx
from flask import current_app
from flask.cli import AppGroup

from app.checker.guard import GuardedTransport
from app.checker.loader import make_loader
from app.checker.probe import probe
from app.checker.recorder import load_health, make_recorder
from app.checker.runner import CheckOutcome, Scheduler, log_outcome, run
from app.checker.state import Policy
from app.config import Config
from app.security.ssrf import NetworkPolicy

logger = logging.getLogger("app.checker")

checker_cli = AppGroup("checker", help="Commands for the background checker.")


def make_client(network_policy: NetworkPolicy) -> httpx.Client:
    """One shared client: it keeps connections open and is safe to use from many threads.

    Every request goes through the guard, so a target can only be reached if its address is
    allowed by the policy. (Because we pass our own transport, httpx ignores HTTP_PROXY and
    friends: the checker connects directly, which the guard needs.)
    """
    return httpx.Client(transport=GuardedTransport(httpx.HTTPTransport(), network_policy))


def stop_on_signals(stop: threading.Event) -> None:
    """Turn Ctrl+C and `docker stop` (SIGTERM) into a clean exit (Twelve-Factor, factor 9)."""

    def handler(signum, frame):
        logger.info("received %s, shutting down", signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


@checker_cli.command("run")
@click.option("--once", is_flag=True, help="Probe every target one time and exit.")
def run_checker(once: bool) -> None:
    """Probe the enabled targets on their schedule and log every state change."""
    app = current_app._get_current_object()
    config: Config = app.config["APP_CONFIG"]
    policy = Policy(config.check_failure_threshold, config.check_recovery_threshold)
    network_policy: NetworkPolicy = app.config["TARGET_POLICY"]
    stop = threading.Event()

    if not once:
        stop_on_signals(stop)

    logger.info(
        "checker starting workers=%d tick=%.1fs failure_threshold=%d recovery_threshold=%d "
        "allowed_networks=%s",
        config.check_max_workers,
        config.check_tick_seconds,
        policy.failure_threshold,
        policy.recovery_threshold,
        ",".join(str(network) for network in network_policy.allowed_networks) or "none",
    )

    with (
        make_client(network_policy) as client,
        ThreadPoolExecutor(config.check_max_workers) as executor,
    ):
        scheduler = Scheduler(probe_fn=partial(probe, client), policy=policy, executor=executor)
        # If the database is down right now we stop with an error and let the platform
        # restart us (fail fast), instead of starting with a wrong picture of every target.
        scheduler.restore(load_health(app))
        record = make_recorder(app)

        def report(outcome: CheckOutcome) -> None:
            log_outcome(outcome)
            record(outcome)

        run(scheduler, make_loader(app), report, stop, config.check_tick_seconds, once=once)

    logger.info("checker stopped")
