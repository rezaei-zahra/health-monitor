import logging

from app import configure_logging, create_app
from app.config import Config


def test_the_app_keeps_its_configuration():
    config = Config.from_env(
        {"REDIS_URL": "redis://h/0", "TELEGRAM_BOT_TOKEN": "1:a", "TELEGRAM_CHAT_ID": "1"}
    )
    assert create_app(config).config["APP_CONFIG"] is config


def test_httpx_does_not_log_every_request_at_info():
    configure_logging("INFO")
    # the Telegram address contains the bot token: httpx must not print it
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
