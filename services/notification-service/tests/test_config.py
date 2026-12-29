import socket

import pytest

from app.config import Config, ConfigError

REDIS = "redis://localhost:6379/0"
EMAIL = {
    "SMTP_HOST": "smtp.example.test",
    "SMTP_FROM": "health@example.test",
    "EMAIL_TO": "ops@example.test, boss@example.test",
}
TELEGRAM = {"TELEGRAM_BOT_TOKEN": "123:secret-token", "TELEGRAM_CHAT_ID": "-100123"}
MINIMAL = {"REDIS_URL": REDIS} | TELEGRAM


def test_defaults():
    config = Config.from_env(MINIMAL)
    assert config.redis_url == REDIS
    assert config.events_stream == "health-events"
    assert config.dead_letter_stream == "health-events-dead"
    assert config.consumer_group == "notification-service"
    assert config.consumer_name == socket.gethostname()
    assert config.batch_size == 10
    assert config.read_block_seconds == 5.0
    assert config.max_attempts == 5
    assert config.retry_after_seconds == 30.0
    assert config.dedup_ttl_seconds == 7 * 24 * 3600
    assert config.log_level == "INFO"


def test_every_setting_can_be_changed():
    config = Config.from_env(
        MINIMAL
        | {
            "EVENTS_STREAM": "evts",
            "DEAD_LETTER_STREAM": "dead",
            "CONSUMER_GROUP": "group-a",
            "CONSUMER_NAME": "worker-1",
            "BATCH_SIZE": "3",
            "READ_BLOCK_SECONDS": "0.5",
            "MAX_ATTEMPTS": "2",
            "RETRY_AFTER_SECONDS": "1.5",
            "DEDUP_TTL_SECONDS": "60",
            "LOG_LEVEL": "debug",
        }
    )
    assert (config.events_stream, config.dead_letter_stream) == ("evts", "dead")
    assert (config.consumer_group, config.consumer_name) == ("group-a", "worker-1")
    assert (config.batch_size, config.read_block_seconds) == (3, 0.5)
    assert (config.max_attempts, config.retry_after_seconds) == (2, 1.5)
    assert config.dedup_ttl_seconds == 60
    assert config.log_level == "DEBUG"


def test_redis_is_required():
    with pytest.raises(ConfigError, match="REDIS_URL is required"):
        Config.from_env(TELEGRAM)


@pytest.mark.parametrize("url", ["localhost:6379", "http://h", "redis://", "redis://[::1"])
def test_a_bad_redis_url_is_refused(url):
    with pytest.raises(ConfigError, match="REDIS_URL"):
        Config.from_env(MINIMAL | {"REDIS_URL": url})


def test_the_error_for_a_bad_redis_url_never_repeats_its_password():
    with pytest.raises(ConfigError) as error:
        Config.from_env(MINIMAL | {"REDIS_URL": "http://:hunter2@host"})
    assert "hunter2" not in str(error.value)


def test_at_least_one_channel_is_required():
    with pytest.raises(ConfigError, match="at least one channel"):
        Config.from_env({"REDIS_URL": REDIS})


def test_email_can_be_the_only_channel():
    config = Config.from_env({"REDIS_URL": REDIS} | EMAIL)
    assert config.email is not None
    assert config.telegram is None
    assert config.email.recipients == ("ops@example.test", "boss@example.test")
    assert (config.email.port, config.email.security) == (587, "starttls")


def test_telegram_can_be_the_only_channel():
    config = Config.from_env(MINIMAL)
    assert config.email is None
    assert config.telegram.chat_id == "-100123"
    assert config.telegram.api_url == "https://api.telegram.org"


def test_both_channels_together():
    config = Config.from_env(MINIMAL | EMAIL)
    assert config.email is not None and config.telegram is not None


@pytest.mark.parametrize("missing", ["SMTP_HOST", "SMTP_FROM", "EMAIL_TO"])
def test_a_half_configured_email_is_refused(missing):
    env = MINIMAL | {k: v for k, v in EMAIL.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        Config.from_env(env)


@pytest.mark.parametrize("missing", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"])
def test_a_half_configured_telegram_is_refused(missing):
    env = {"REDIS_URL": REDIS} | EMAIL | {k: v for k, v in TELEGRAM.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        Config.from_env(env)


def test_the_smtp_login_needs_both_user_and_password():
    with pytest.raises(ConfigError, match="SMTP_USER and SMTP_PASSWORD"):
        Config.from_env(MINIMAL | EMAIL | {"SMTP_USER": "u"})


@pytest.mark.parametrize("security", ["starttls", "ssl", "none"])
def test_the_smtp_security_choices(security):
    config = Config.from_env(
        {"REDIS_URL": REDIS} | EMAIL | {"SMTP_SECURITY": security, "SMTP_PORT": "2525"}
    )
    assert (config.email.security, config.email.port) == (security, 2525)


def test_an_unknown_smtp_security_is_refused():
    with pytest.raises(ConfigError, match="SMTP_SECURITY"):
        Config.from_env({"REDIS_URL": REDIS} | EMAIL | {"SMTP_SECURITY": "maybe"})


@pytest.mark.parametrize("to", ["not-an-address", "a@b.test, nope", "a b@c.test"])
def test_bad_recipients_are_refused(to):
    with pytest.raises(ConfigError, match="EMAIL_TO"):
        Config.from_env({"REDIS_URL": REDIS} | EMAIL | {"EMAIL_TO": to})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BATCH_SIZE", "0"),
        ("MAX_ATTEMPTS", "-1"),
        ("MAX_ATTEMPTS", "abc"),
        ("DEDUP_TTL_SECONDS", "0"),
        ("READ_BLOCK_SECONDS", "0"),
        ("READ_BLOCK_SECONDS", "nan"),
        ("RETRY_AFTER_SECONDS", "inf"),
        ("SMTP_PORT", "70000"),
    ],
)
def test_bad_numbers_name_the_variable(name, value):
    with pytest.raises(ConfigError, match=name):
        Config.from_env({"REDIS_URL": REDIS} | EMAIL | {name: value})


@pytest.mark.parametrize("name", ["EVENTS_STREAM", "DEAD_LETTER_STREAM", "CONSUMER_GROUP"])
def test_bad_names_are_refused(name):
    with pytest.raises(ConfigError, match=name):
        Config.from_env(MINIMAL | {name: "has space"})


def test_the_secrets_never_show_in_the_text_form_of_the_config():
    config = Config.from_env(
        {"REDIS_URL": "redis://:redis-pass@h/0"}
        | EMAIL
        | TELEGRAM
        | {"SMTP_USER": "u", "SMTP_PASSWORD": "smtp-pass"}
    )
    text = repr(config)
    for secret in ("redis-pass", "smtp-pass", "secret-token"):
        assert secret not in text


def test_the_telegram_address_is_cleaned():
    config = Config.from_env(MINIMAL | {"TELEGRAM_API_URL": "http://127.0.0.1:9000/"})
    assert config.telegram.api_url == "http://127.0.0.1:9000"
