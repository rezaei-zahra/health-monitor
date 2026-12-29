"""Build the Redis client."""

from redis import Redis

from app.config import Config

# Slack on top of the blocking read: the server may answer a moment after the block time.
TIMEOUT_SLACK_SECONDS = 5


def make_redis(config: Config) -> Redis:
    """A client that gives up instead of waiting forever.
    The consumer asks Redis to hold the connection open for up to `read_block_seconds`
    (XREADGROUP BLOCK). The socket timeout must be longer than that, or every quiet period
    would look like a broken connection.
    """
    timeout = config.read_block_seconds + TIMEOUT_SLACK_SECONDS
    return Redis.from_url(
        config.redis_url,
        socket_timeout=timeout,
        socket_connect_timeout=5,
        health_check_interval=30,
    )
