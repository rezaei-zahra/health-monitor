from ipaddress import ip_network

import pytest

from app import create_app
from app.config import Config, ConfigError


def test_database_url_is_required():
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        Config.from_env({})


def test_blank_database_url_is_rejected():
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        Config.from_env({"DATABASE_URL": "   "})


def test_defaults():
    config = Config.from_env({"DATABASE_URL": "sqlite://"})

    assert config.database_url == "sqlite://"
    assert config.log_level == "INFO"


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_postgres_urls_use_the_psycopg_3_driver(scheme):
    config = Config.from_env({"DATABASE_URL": f"{scheme}://u:p@db:5432/health"})

    assert config.database_url == "postgresql+psycopg://u:p@db:5432/health"


def test_log_level_is_case_insensitive():
    config = Config.from_env({"DATABASE_URL": "sqlite://", "LOG_LEVEL": "debug"})

    assert config.log_level == "DEBUG"


def test_unknown_log_level_is_rejected():
    with pytest.raises(ConfigError, match="LOG_LEVEL"):
        Config.from_env({"DATABASE_URL": "sqlite://", "LOG_LEVEL": "LOUD"})


def test_checker_defaults():
    config = Config.from_env({"DATABASE_URL": "sqlite://"})

    assert config.check_failure_threshold == 3
    assert config.check_recovery_threshold == 2
    assert config.check_tick_seconds == 1.0
    assert config.check_max_workers == 10


def test_by_default_only_public_addresses_may_be_probed():
    config = Config.from_env({"DATABASE_URL": "sqlite://"})

    assert config.target_allowed_networks == ()


def test_allowed_networks_can_be_listed():
    config = Config.from_env(
        {
            "DATABASE_URL": "sqlite://",
            "TARGET_ALLOWED_NETWORKS": "10.0.0.0/8, 127.0.0.0/8",
        }
    )

    assert config.target_allowed_networks == (
        ip_network("10.0.0.0/8"),
        ip_network("127.0.0.0/8"),
    )


def test_the_application_builds_its_policy_from_the_configuration():
    config = Config.from_env(
        {
            "DATABASE_URL": "sqlite://",
            "TARGET_ALLOWED_NETWORKS": "10.0.0.0/8",
        }
    )

    app = create_app(config)

    assert app.config["TARGET_POLICY"].allowed_networks == (ip_network("10.0.0.0/8"),)


@pytest.mark.parametrize(
    "value",
    ["banana", "10.0.0.5/8", "169.254.0.0/16", "0.0.0.0/0"],
)
def test_bad_allowed_networks_name_the_variable(value):
    with pytest.raises(ConfigError, match="TARGET_ALLOWED_NETWORKS"):
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                "TARGET_ALLOWED_NETWORKS": value,
            }
        )


def test_checker_settings_can_be_overridden():
    config = Config.from_env(
        {
            "DATABASE_URL": "sqlite://",
            "CHECK_FAILURE_THRESHOLD": "5",
            "CHECK_RECOVERY_THRESHOLD": "4",
            "CHECK_TICK_SECONDS": "0.5",
            "CHECK_MAX_WORKERS": "20",
        }
    )

    assert config.check_failure_threshold == 5
    assert config.check_recovery_threshold == 4
    assert config.check_tick_seconds == 0.5
    assert config.check_max_workers == 20


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHECK_FAILURE_THRESHOLD", "0"),
        ("CHECK_RECOVERY_THRESHOLD", "-1"),
        ("CHECK_MAX_WORKERS", "many"),
        ("CHECK_MAX_WORKERS", "2.5"),
        ("CHECK_TICK_SECONDS", "0"),
        ("CHECK_TICK_SECONDS", "soon"),
    ],
)
def test_bad_checker_settings_name_the_variable(name, value):
    with pytest.raises(ConfigError, match=name):
        Config.from_env({"DATABASE_URL": "sqlite://", name: value})


# --- events (the outbox and the Redis Stream) ----------------------------------


def test_events_settings_have_defaults_and_redis_is_optional():
    config = Config.from_env({"DATABASE_URL": "sqlite://"})

    assert config.redis_url is None
    assert config.events_stream == "health-events"
    assert config.events_stream_maxlen == 10000
    assert config.outbox_batch_size == 100
    assert config.outbox_poll_seconds == 1.0


def test_events_settings_can_be_changed():
    config = Config.from_env(
        {
            "DATABASE_URL": "sqlite://",
            "REDIS_URL": "redis://cache:6379/1",
            "EVENTS_STREAM": "my-events",
            "EVENTS_STREAM_MAXLEN": "500",
            "OUTBOX_BATCH_SIZE": "10",
            "OUTBOX_POLL_SECONDS": "0.25",
        }
    )

    assert config.redis_url == "redis://cache:6379/1"
    assert config.events_stream == "my-events"
    assert config.events_stream_maxlen == 500
    assert config.outbox_batch_size == 10
    assert config.outbox_poll_seconds == 0.25


@pytest.mark.parametrize(
    "url",
    [
        "redis://localhost:6379/0",
        "rediss://h:6380",
        "unix:///tmp/r.sock",
    ],
)
def test_the_redis_url_schemes_we_accept(url):
    config = Config.from_env(
        {
            "DATABASE_URL": "sqlite://",
            "REDIS_URL": url,
        }
    )

    assert config.redis_url == url


@pytest.mark.parametrize(
    "url",
    [
        "localhost:6379",
        "http://localhost",
        "redis://",
        "not a url",
    ],
)
def test_a_bad_redis_url_is_refused(url):
    with pytest.raises(ConfigError, match="REDIS_URL"):
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                "REDIS_URL": url,
            }
        )


def test_the_error_for_a_bad_redis_url_never_repeats_its_password():
    with pytest.raises(ConfigError) as error:
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                "REDIS_URL": "http://:hunter2@host",
            }
        )

    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EVENTS_STREAM_MAXLEN", "0"),
        ("OUTBOX_BATCH_SIZE", "-1"),
        ("OUTBOX_BATCH_SIZE", "abc"),
        ("OUTBOX_POLL_SECONDS", "0"),
        ("OUTBOX_POLL_SECONDS", "nan"),
    ],
)
def test_bad_numbers_name_the_variable(name, value):
    with pytest.raises(ConfigError, match=name):
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                name: value,
            }
        )


@pytest.mark.parametrize(
    "name",
    [
        "",
        "has space",
        "a" * 201,
        "line\nbreak",
    ],
)
def test_a_bad_stream_name_is_refused(name):
    with pytest.raises(ConfigError, match="EVENTS_STREAM"):
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                "EVENTS_STREAM": name,
            }
        )


def test_a_redis_url_that_cannot_even_be_parsed_is_refused_without_a_crash():
    with pytest.raises(ConfigError, match="REDIS_URL"):
        Config.from_env(
            {
                "DATABASE_URL": "sqlite://",
                "REDIS_URL": "redis://[::1",
            }
        )
