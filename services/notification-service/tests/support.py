"""Helpers shared by the consumer tests."""

import json
import uuid

from app.channels.base import SendError
from app.config import Config


class FakeChannel:
    """Remembers what it was asked to send. `outcomes` is a list of what each call does:
    None to succeed, or an exception to raise. When the list runs out, calls succeed.
    """

    def __init__(self, name="fake", outcomes=()):
        self.name = name
        self.outcomes = list(outcomes)
        self.sent: list[str] = []

    def send(self, message) -> None:
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome is not None:
                raise outcome
        self.sent.append(message.subject)


def temporary(text="busy"):
    return SendError(text, permanent=False)


def permanent(text="refused"):
    return SendError(text, permanent=True)


def make_config(names, redis_url, **overrides) -> Config:
    import dataclasses

    base = Config.from_env(
        {
            "REDIS_URL": redis_url,
            "TELEGRAM_BOT_TOKEN": "1:a",
            "TELEGRAM_CHAT_ID": "1",
            "CONSUMER_NAME": "worker-1",
            "RETRY_AFTER_SECONDS": "0.05",
            "READ_BLOCK_SECONDS": "0.05",
            "MAX_ATTEMPTS": "3",
        }
        | names
    )
    return dataclasses.replace(base, **overrides)


def add_event(client, stream, to="down", previous="up", name="demo", event_id=None, **fields):
    """Put an event on the stream the way health-service's relay does."""
    event_id = event_id or str(uuid.uuid4())
    payload = {
        "target_id": str(uuid.uuid4()),
        "target_name": name,
        "from": previous,
        "to": to,
        "at": "2026-12-26T07:22:12+00:00",
        "reason": "timeout" if to == "down" else None,
    }
    entry = {
        "event_id": event_id,
        "type": "target.state_changed",
        "payload": json.dumps(payload),
    } | fields
    return client.xadd(stream, entry), event_id


def pending(client, config) -> int:
    return client.xpending(config.events_stream, config.consumer_group)["pending"]


def dead_letters(client, config) -> list[dict]:
    return [
        {k.decode(): v.decode() for k, v in fields.items()}
        for _, fields in client.xrange(config.dead_letter_stream)
    ]
