"""The `flask outbox relay` command: the relay is its own process (Twelve-Factor, factor 8)."""

import logging
import threading

import click
from flask import current_app
from flask.cli import AppGroup

from app.checker.cli import stop_on_signals
from app.config import Config
from app.outbox.relay import run
from app.outbox.stream import RedisStreamPublisher, make_redis

logger = logging.getLogger("app.outbox")
outbox_cli = AppGroup("outbox", help="Commands for the events outbox.")


def make_publisher(config: Config) -> RedisStreamPublisher:
    if not config.redis_url:
        raise click.ClickException(
            "REDIS_URL is required to publish events, for example redis://localhost:6379/0"
        )
    return RedisStreamPublisher(
        make_redis(config.redis_url), config.events_stream, config.events_stream_maxlen
    )


@outbox_cli.command("relay")
@click.option("--once", is_flag=True, help="Send what is waiting now and exit.")
def relay_command(once: bool) -> None:
    """Send the events waiting in the outbox table to the Redis Stream."""
    app = current_app._get_current_object()
    config: Config = app.config["APP_CONFIG"]
    publisher = make_publisher(config)
    stop = threading.Event()
    if not once:
        stop_on_signals(stop)
    # The Redis URL is left out on purpose: it usually holds the password.
    logger.info(
        "outbox relay starting stream=%s batch=%d poll=%.1fs",
        config.events_stream,
        config.outbox_batch_size,
        config.outbox_poll_seconds,
    )
    run(
        app,
        publisher,
        stop,
        batch_size=config.outbox_batch_size,
        poll_seconds=config.outbox_poll_seconds,
        once=once,
    )
    logger.info("outbox relay stopped")
