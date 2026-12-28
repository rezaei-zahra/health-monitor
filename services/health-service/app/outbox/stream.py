"""Hand events to a Redis Stream."""

import json

import redis
from redis import Redis

from app.models import OutboxEvent
from app.outbox.relay import PublishError


def make_redis(url: str) -> Redis:
    """A Redis client that gives up instead of waiting forever.

    Without the timeouts a Redis that stops answering (but does not close the connection)
    would freeze the relay for good, and nothing would be logged.
    """
    return Redis.from_url(
        url,
        socket_timeout=5,
        socket_connect_timeout=5,
        health_check_interval=30,
    )


class RedisStreamPublisher:
    """Adds each event to a stream with XADD."""

    def __init__(self, client: Redis, stream: str, maxlen: int) -> None:
        self._client = client
        self._stream = stream
        self._maxlen = maxlen

    def publish(self, event: OutboxEvent) -> None:
        # A stream entry is a set of text fields. The payload travels as one JSON text field.
        fields = {
            "event_id": str(event.event_id),
            "type": event.event_type,
            "payload": json.dumps(event.payload, separators=(",", ":")),
        }
        try:
            # maxlen with approximate=True ("MAXLEN ~"): trim old entries, but cheaply, in
            # whole blocks. The stream then never grows without limit.
            self._client.xadd(self._stream, fields, maxlen=self._maxlen, approximate=True)
        except redis.RedisError as exc:
            raise PublishError(str(exc)) from exc
