import pytest

from app.config import Config, ConfigError

MINIMAL = {"UPSTREAM_URL": "http://localhost:5001"}


def test_defaults():
    config = Config.from_env(MINIMAL)
    assert config.upstream_url == "http://localhost:5001"
    assert config.upstream_timeout_seconds == 10.0
    assert config.max_body_bytes == 65536
    assert config.log_level == "INFO"


def test_every_setting_can_be_changed():
    config = Config.from_env(
        MINIMAL
        | {
            "UPSTREAM_TIMEOUT_SECONDS": "2.5",
            "MAX_BODY_BYTES": "1024",
            "LOG_LEVEL": "debug",
        }
    )
    assert config.upstream_timeout_seconds == 2.5
    assert config.max_body_bytes == 1024
    assert config.log_level == "DEBUG"


def test_a_trailing_slash_on_the_upstream_url_is_dropped():
    assert Config.from_env({"UPSTREAM_URL": "http://health:5001/"}).upstream_url == (
        "http://health:5001"
    )


def test_the_upstream_url_is_required():
    with pytest.raises(ConfigError, match="UPSTREAM_URL is required"):
        Config.from_env({})


@pytest.mark.parametrize(
    "url", ["localhost:5001", "ftp://health:5001", "http://", "http://health:5001/api", " "]
)
def test_a_bad_upstream_url_is_refused(url):
    with pytest.raises(ConfigError, match="UPSTREAM_URL"):
        Config.from_env({"UPSTREAM_URL": url})


@pytest.mark.parametrize("value", ["0", "-1", "abc", "nan", "inf", ""])
def test_a_bad_timeout_names_the_variable(value):
    with pytest.raises(ConfigError, match="UPSTREAM_TIMEOUT_SECONDS"):
        Config.from_env(MINIMAL | {"UPSTREAM_TIMEOUT_SECONDS": value})


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "abc", ""])
def test_a_bad_body_limit_names_the_variable(value):
    with pytest.raises(ConfigError, match="MAX_BODY_BYTES"):
        Config.from_env(MINIMAL | {"MAX_BODY_BYTES": value})


def test_an_unknown_log_level_is_refused():
    with pytest.raises(ConfigError, match="LOG_LEVEL"):
        Config.from_env(MINIMAL | {"LOG_LEVEL": "LOUD"})
