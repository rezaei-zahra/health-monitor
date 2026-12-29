import logging

import pytest
import redis

from app import create_app
from app.channels.email import EmailChannel
from app.channels.telegram import TelegramChannel
from app.cli import make_channels
from app.config import Config
from app.redis_client import make_redis

BASE = {"REDIS_URL": "redis://user:s3cret@localhost:6379/0"}  # noqa: S105
TELEGRAM = {"TELEGRAM_BOT_TOKEN": "123:tokentoken", "TELEGRAM_CHAT_ID": "1"}
EMAIL = {"SMTP_HOST": "localhost", "SMTP_FROM": "a@x.org", "EMAIL_TO": "b@x.org"}


def config(*parts, **extra):
    env = dict(BASE)
    for part in parts:
        env |= part
    return Config.from_env(env | extra)


# --- the Redis client -----------------------------------------------------------------------
def test_the_redis_timeout_is_longer_than_the_blocking_read():
    cfg = config(TELEGRAM, READ_BLOCK_SECONDS="7")
    kwargs = make_redis(cfg).connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] > 7
    assert kwargs["socket_connect_timeout"] is not None


# --- channels from configuration --------------------------------------------------------------
def test_only_the_configured_channels_are_built():
    assert [type(c) for c in make_channels(config(TELEGRAM))] == [TelegramChannel]
    assert [type(c) for c in make_channels(config(EMAIL))] == [EmailChannel]
    both = make_channels(config(TELEGRAM, EMAIL))
    assert sorted(c.name for c in both) == ["email", "telegram"]


# --- health endpoints ---------------------------------------------------------------------------
@pytest.fixture
def web():
    app = create_app(config(TELEGRAM))
    return app, app.test_client()


def test_healthz_does_not_need_redis(web):
    app, client = web
    app.extensions["redis"] = BrokenRedis()
    assert client.get("/healthz").get_json() == {"status": "ok"}


class BrokenRedis:
    def ping(self):
        raise redis.ConnectionError("Error 111 connecting to redis://user:s3cret@localhost")


class FineRedis:
    def ping(self):
        return True


def test_readyz_is_ready_when_redis_answers(web):
    app, client = web
    app.extensions["redis"] = FineRedis()
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ready"}


def test_readyz_says_503_and_leaks_nothing_when_redis_is_down(web, caplog):
    app, client = web
    app.extensions["redis"] = BrokenRedis()
    with caplog.at_level(logging.WARNING):
        response = client.get("/readyz")
    assert response.status_code == 503
    assert "s3cret" not in response.get_data(as_text=True)
    assert "s3cret" not in caplog.text
    assert "ConnectionError" in caplog.text


# --- the command ------------------------------------------------------------------------------
def test_run_once_handles_waiting_events_and_never_logs_secrets(
    monkeypatch, capsys, redis_url, client, names
):
    from tests.support import FakeChannel, add_event, make_config

    cfg = make_config(names, redis_url)
    channel = FakeChannel()
    monkeypatch.setattr("app.cli.make_channels", lambda _config: [channel])
    add_event(client, cfg.events_stream, name="svc")
    app = create_app(cfg)
    result = app.test_cli_runner().invoke(args=["notifier", "run", "--once"])
    log = capsys.readouterr().out  # configure_logging sends the log to stdout
    assert result.exit_code == 0, result.output
    assert channel.sent == ["[DOWN] svc"]
    assert "notifier starting" in log
    assert "notifier stopped" in log
    assert "1:a" not in log  # the Telegram token of make_config
    assert redis_url not in log


def test_run_once_creates_the_group_when_nothing_was_ever_written(
    monkeypatch, redis_url, client, names
):
    from tests.support import FakeChannel, make_config

    cfg = make_config(names, redis_url)
    monkeypatch.setattr("app.cli.make_channels", lambda _config: [FakeChannel()])
    result = create_app(cfg).test_cli_runner().invoke(args=["notifier", "run", "--once"])
    assert result.exit_code == 0, result.output
    assert client.xinfo_groups(cfg.events_stream)[0]["name"].decode() == cfg.consumer_group
