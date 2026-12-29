import logging
import os
import sys

from flask import Flask

from app.cli import notifier_cli
from app.config import Config
from app.controllers import health
from app.redis_client import make_redis


def configure_logging(level: str) -> None:
    """Send logs to stdout and let the platform collect them (Twelve-Factor, factor 11)."""
    logging.basicConfig(
        level=level,
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )
    # httpx writes one INFO line per request, and the Telegram address contains the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(config: Config | None = None) -> Flask:
    if config is None:
        config = Config.from_env(os.environ)

    configure_logging(config.log_level)

    app = Flask(__name__)
    app.config["APP_CONFIG"] = config

    # Creating the client does not connect: the first command does.
    app.extensions["redis"] = make_redis(config)

    app.cli.add_command(notifier_cli)
    app.register_blueprint(health.bp)

    return app
