import pytest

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
