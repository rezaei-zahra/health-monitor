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
        {"DATABASE_URL": "sqlite://", "TARGET_ALLOWED_NETWORKS": "10.0.0.0/8, 127.0.0.0/8"}
    )

    assert config.target_allowed_networks == (ip_network("10.0.0.0/8"), ip_network("127.0.0.0/8"))


def test_the_application_builds_its_policy_from_the_configuration():
    config = Config.from_env({"DATABASE_URL": "sqlite://", "TARGET_ALLOWED_NETWORKS": "10.0.0.0/8"})

    app = create_app(config)

    assert app.config["TARGET_POLICY"].allowed_networks == (ip_network("10.0.0.0/8"),)


@pytest.mark.parametrize("value", ["banana", "10.0.0.5/8", "169.254.0.0/16", "0.0.0.0/0"])
def test_bad_allowed_networks_name_the_variable(value):
    with pytest.raises(ConfigError, match="TARGET_ALLOWED_NETWORKS"):
        Config.from_env({"DATABASE_URL": "sqlite://", "TARGET_ALLOWED_NETWORKS": value})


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
