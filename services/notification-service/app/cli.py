"""The `flask notifier run` command: the notifier is its own process (Twelve-Factor, factor 8)."""

import logging
import signal
import threading

import click
from flask import current_app
from flask.cli import AppGroup

from app.channels.base import Channel
from app.channels.email import EmailChannel
from app.channels.telegram import TelegramChannel
from app.config import Config
from app.consumer import Consumer

logger = logging.getLogger("app.notifier")
notifier_cli = AppGroup("notifier", help="Commands for the notification service.")


def make_channels(config: Config) -> list[Channel]:
    channels: list[Channel] = []
    if config.email is not None:
        channels.append(EmailChannel(config.email))
    if config.telegram is not None:
        channels.append(TelegramChannel(config.telegram))
    return channels


def stop_on_signals(stop: threading.Event) -> None:
    """Turn Ctrl+C and `docker stop` (SIGTERM) into a clean exit (Twelve-Factor, factor 9)."""

    def handler(signum, frame):
        logger.info("received %s, shutting down", signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


@notifier_cli.command("run")
@click.option("--once", is_flag=True, help="Handle what is waiting now and exit.")
def run_command(once: bool) -> None:
    """Read health events and send notifications."""
    app = current_app._get_current_object()
    config: Config = app.config["APP_CONFIG"]
    consumer = Consumer(app.extensions["redis"], config, make_channels(config))
    stop = threading.Event()
    if not once:
        stop_on_signals(stop)
    # Only names and numbers: the Redis URL and the channel secrets stay out of the log.
    logger.info(
        "notifier starting stream=%s group=%s consumer=%s channels=%s",
        config.events_stream,
        config.consumer_group,
        config.consumer_name,
        ",".join(channel.name for channel in consumer.channels),
    )
    if once:
        consumer.setup()
        consumer.poll()
    else:
        consumer.run(stop)
    logger.info("notifier stopped")
