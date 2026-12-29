import os
import uuid

import pytest
import redis

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL")


@pytest.fixture
def redis_url():
    if not TEST_REDIS_URL:
        pytest.skip("set TEST_REDIS_URL to run the tests that need a real Redis")
    return TEST_REDIS_URL


@pytest.fixture
def client(redis_url):
    return redis.Redis.from_url(redis_url)


@pytest.fixture
def names(client):
    """Stream, dead-letter stream and group names nobody else uses; removed after the test."""
    suffix = uuid.uuid4().hex[:12]
    names = {
        "EVENTS_STREAM": f"test-events-{suffix}",
        "DEAD_LETTER_STREAM": f"test-dead-{suffix}",
        "CONSUMER_GROUP": f"test-group-{suffix}",
    }
    yield names
    client.delete(names["EVENTS_STREAM"], names["DEAD_LETTER_STREAM"])
    for key in client.scan_iter(f"{names['CONSUMER_GROUP']}:*"):
        client.delete(key)
