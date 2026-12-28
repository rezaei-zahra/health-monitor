import logging

from app import configure_logging, create_app
from app.config import Config


def test_the_app_keeps_its_configuration():
    config = Config.from_env(
        {
            "UPSTREAM_URL": "http://localhost:5001",
            "API_KEYS": "alice:" + "a" * 64,
        }
    )
    assert create_app(config).config["APP_CONFIG"] is config


def test_httpx_does_not_log_every_request_at_info():
    configure_logging("INFO")
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx").isEnabledFor(logging.WARNING)
