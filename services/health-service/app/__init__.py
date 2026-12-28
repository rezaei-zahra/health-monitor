import logging
import os
import sys

from flask import Flask

# Importing the models registers their tables on db.metadata.
# Without this import, `flask db migrate` would see an empty database design.
from app import models  # noqa: F401
from app.access_log import init_access_log
from app.checker.cli import checker_cli
from app.config import Config
from app.controllers import health, status, targets
from app.errors import register_error_handlers
from app.extensions import db, migrate
from app.outbox.cli import outbox_cli
from app.request_id import RequestIdFilter, init_request_id
from app.security.ssrf import NetworkPolicy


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

    # httpx writes one INFO line per request; that would bury our own state-change lines.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(config: Config | None = None) -> Flask:
    if config is None:
        config = Config.from_env(os.environ)

    configure_logging(config.log_level)

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = config.database_url
    app.config["APP_CONFIG"] = config  # the checker command reads its settings from here

    # One policy for the whole application: the API and the checker must agree on it.
    app.config["TARGET_POLICY"] = NetworkPolicy(allowed_networks=config.target_allowed_networks)

    # after_request hooks run in reverse order: the access log goes first so it runs last.
    init_access_log(app)
    init_request_id(app)

    db.init_app(app)
    migrate.init_app(app, db)

    app.cli.add_command(checker_cli)
    app.cli.add_command(outbox_cli)

    app.register_blueprint(health.bp)
    app.register_blueprint(targets.bp)
    app.register_blueprint(status.bp)
    register_error_handlers(app)

    return app
