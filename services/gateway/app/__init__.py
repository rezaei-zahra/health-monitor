import logging
import os
import sys

from flask import Flask

from app.access_log import init_access_log
from app.config import Config
from app.errors import register_error_handlers
from app.request_id import RequestIdFilter, init_request_id


def configure_logging(level: str) -> None:
    """Send logs to stdout and let the platform collect them (Twelve-Factor, factor 11)."""
    logging.basicConfig(
        level=level,
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s",
        force=True,
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RequestIdFilter())
    # httpx writes one INFO line per request; our own access log says it better.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(config: Config | None = None) -> Flask:
    if config is None:
        config = Config.from_env(os.environ)
    configure_logging(config.log_level)
    app = Flask(__name__)
    app.config["APP_CONFIG"] = config
    app.config["MAX_CONTENT_LENGTH"] = config.max_body_bytes
    # after_request hooks run in reverse order: the access log is registered first so it runs
    # last and sees the final response.
    init_access_log(app)
    init_request_id(app)
    register_error_handlers(app)
    return app
