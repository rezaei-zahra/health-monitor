import dataclasses
import logging

import pytest
from tests.outbox_support import FakePublisher, add_events

from app.extensions import db
from app.models import OutboxEvent
from app.outbox import cli


@pytest.fixture
def with_redis(tables):
    config = tables.config["APP_CONFIG"]
    tables.config["APP_CONFIG"] = dataclasses.replace(config, redis_url="redis://example.test/0")
    return tables


def invoke(app, *args):
    return app.test_cli_runner().invoke(args=["outbox", "relay", *args])


def test_without_a_redis_url_it_refuses_with_a_clear_message(tables):
    result = invoke(tables, "--once")
    assert result.exit_code != 0
    assert "REDIS_URL is required" in result.output


def test_once_sends_everything_that_is_waiting_and_exits(with_redis, monkeypatch):
    add_events(3)
    publisher = FakePublisher()
    monkeypatch.setattr(cli, "make_publisher", lambda config: publisher)
    result = invoke(with_redis, "--once")
    assert result.exit_code == 0, result.output
    assert publisher.sent == [1, 2, 3]
    db.session.expire_all()
    assert db.session.query(OutboxEvent).filter(OutboxEvent.published_at.is_(None)).count() == 0


def test_the_start_up_line_shows_the_settings_but_never_the_password(
    with_redis, monkeypatch, caplog
):
    config = with_redis.config["APP_CONFIG"]
    with_redis.config["APP_CONFIG"] = dataclasses.replace(
        config, redis_url="redis://:hunter2@example.test/0"
    )
    monkeypatch.setattr(cli, "make_publisher", lambda config: FakePublisher())
    with caplog.at_level(logging.INFO, logger="app.outbox"):
        invoke(with_redis, "--once")
    assert "stream=health-events" in caplog.text
    assert "hunter2" not in caplog.text


def test_once_with_redis_down_leaves_the_events_and_says_so(with_redis, monkeypatch, caplog):
    add_events(2)
    monkeypatch.setattr(cli, "make_publisher", lambda config: FakePublisher(fail_on=0))
    with caplog.at_level(logging.WARNING, logger="app.outbox"):
        result = invoke(with_redis, "--once")
    assert result.exit_code == 0
    assert "will retry" in caplog.text
    assert db.session.query(OutboxEvent).filter(OutboxEvent.published_at.is_(None)).count() == 2


def test_make_publisher_builds_a_redis_stream_publisher(with_redis):
    from app.outbox.stream import RedisStreamPublisher

    publisher = cli.make_publisher(with_redis.config["APP_CONFIG"])
    assert isinstance(publisher, RedisStreamPublisher)
