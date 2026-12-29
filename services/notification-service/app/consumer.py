"""Read events from the Redis Stream as a member of a consumer group, and send the messages.

Vocabulary:
consumer group a named reader of the stream. Redis remembers how far the group has read and
gives each entry to only one consumer of the group.
pending an entry that was handed to a consumer and not yet acknowledged (XACK).
If the consumer dies, the entry stays pending and someone else can take it.
"""

import logging
import threading

import redis
from redis import Redis

from app.channels.base import Channel, SendError
from app.config import Config
from app.events import InvalidEventError, StateChange, UnsupportedEventError, parse_entry
from app.messages import message_for

logger = logging.getLogger("app.consumer")
DEAD_LETTER_MAXLEN = 1000


class Consumer:
    def __init__(self, client: Redis, config: Config, channels: list[Channel]) -> None:
        self._client = client
        self._config = config
        self._channels = channels

    @property
    def channels(self) -> list[Channel]:
        return self._channels

    # --- the group ---------------------------------------------------------------------------
    def setup(self) -> None:
        """Create the group (and the stream, if nobody wrote to it yet). Safe to repeat."""
        try:
            # "0": start from the very first entry, so events written before the group
            # existed are not lost. ("$" would mean "only what comes from now on".)
            self._client.xgroup_create(
                self._config.events_stream,
                self._config.consumer_group,
                id="0",
                mkstream=True,
            )
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise  # the group exists already: that is fine

    def run(self, stop: threading.Event) -> None:
        """Work until `stop` is set. Redis going away or a bug in one round does not end it."""
        while not stop.is_set():
            try:
                self.setup()
                break
            except redis.RedisError as exc:
                logger.warning("cannot reach Redis to set up the group, will retry: %s", exc)
                stop.wait(self._config.retry_after_seconds)

        while not stop.is_set():
            try:
                self.poll()
            except redis.RedisError as exc:
                logger.warning("Redis problem, will retry: %s", exc)

                if "NOGROUP" in str(exc):
                    self._recreate_group()

                stop.wait(1.0)

            except Exception:
                logger.exception("unexpected error while handling events, will retry")
                stop.wait(1.0)

    def _recreate_group(self) -> None:
        """Redis lost the stream or the group: make the group again."""
        try:
            self.setup()
            logger.warning("the consumer group was missing and has been created again")
        except redis.RedisError as exc:
            logger.warning("cannot create the group again, will retry: %s", exc)

    # --- one round ---------------------------------------------------------------------------
    def poll(self) -> int:
        """Take over entries that were left waiting, then read new ones. Returns how many."""
        handled = self._take_over_waiting()

        # ">" means "entries nobody in the group has been given yet".
        # Waits up to the block time.
        answer = self._client.xreadgroup(
            self._config.consumer_group,
            self._config.consumer_name,
            {self._config.events_stream: ">"},
            count=self._config.batch_size,
            block=int(self._config.read_block_seconds * 1000),
        )

        for _stream, entries in answer or []:
            for entry_id, fields in entries:
                self._handle(entry_id, fields, attempt=1)
                handled += 1

        return handled

    def _take_over_waiting(self) -> int:
        idle_ms = int(self._config.retry_after_seconds * 1000)

        waiting = self._client.xpending_range(
            self._config.events_stream,
            self._config.consumer_group,
            min="-",
            max="+",
            count=self._config.batch_size,
            idle=idle_ms,
        )

        handled = 0

        for item in waiting:
            entry_id, delivered = item["message_id"], item["times_delivered"]

            if delivered >= self._config.max_attempts:
                self._give_up(entry_id, f"gave up after {delivered} attempts")
                handled += 1
                continue

            # XCLAIM makes the entry ours (if nobody was quicker) and counts one more delivery.
            claimed = self._client.xclaim(
                self._config.events_stream,
                self._config.consumer_group,
                self._config.consumer_name,
                min_idle_time=idle_ms,
                message_ids=[entry_id],
            )

            for claimed_id, fields in claimed:
                if fields is None:
                    self._forget(claimed_id)
                    continue

                self._handle(claimed_id, fields, attempt=delivered + 1)
                handled += 1

        return handled

    # --- one entry ---------------------------------------------------------------------------
    def _handle(self, entry_id: bytes, fields: dict, attempt: int) -> None:
        try:
            change = parse_entry(fields)
        except UnsupportedEventError as exc:
            logger.info("entry %s skipped: %s", _text(entry_id), exc)
            self._ack(entry_id)
            return
        except InvalidEventError as exc:
            self._dead_letter(entry_id, fields, f"invalid entry: {exc}")
            return

        message = message_for(change)

        if message is None:
            self._ack(entry_id)
            return

        failures = self._send_everywhere(change, message, attempt)

        if not failures:
            self._ack(entry_id)
        elif any(error.permanent for _channel, error in failures):
            reasons = "; ".join(f"{name}: {error}" for name, error in failures)
            self._dead_letter(entry_id, fields, f"permanent failure, {reasons}")
        # Otherwise: leave it pending; it will be taken over again after the retry time.

    def _send_everywhere(self, change: StateChange, message, attempt: int):
        failures = []

        for channel in self._channels:
            key = f"{self._config.consumer_group}:notified:{change.event_id}:{channel.name}"

            if self._client.exists(key):
                continue  # this channel already has it: a duplicate, or a retry for another channel

            try:
                channel.send(message)

            except SendError as exc:
                logger.warning(
                    "event=%s channel=%s attempt=%d failed (%s): %s",
                    change.event_id,
                    channel.name,
                    attempt,
                    "permanent" if exc.permanent else "temporary",
                    exc,
                )
                failures.append((channel.name, exc))

            except Exception as exc:
                # A bug in a channel must not stop the others or the loop. Treat it as temporary.
                logger.exception("event=%s channel=%s crashed", change.event_id, channel.name)
                failures.append((channel.name, SendError(f"crashed: {exc}")))

            else:
                # Written down only AFTER the send. If we die between the two, the message is
                # sent again (a duplicate), never skipped (a loss).
                self._client.set(key, "1", ex=self._config.dedup_ttl_seconds)

                logger.info(
                    "event=%s channel=%s sent kind=%s",
                    change.event_id,
                    channel.name,
                    message.kind,
                )

        return failures

    # --- finishing an entry -------------------------------------------------------------------
    def _ack(self, entry_id: bytes) -> None:
        self._client.xack(self._config.events_stream, self._config.consumer_group, entry_id)

    def _forget(self, entry_id: bytes) -> None:
        logger.warning(
            "entry %s was trimmed from the stream before it was handled", _text(entry_id)
        )
        self._ack(entry_id)

    def _give_up(self, entry_id: bytes, reason: str) -> None:
        found = self._client.xrange(self._config.events_stream, entry_id, entry_id)

        if not found:
            self._forget(entry_id)
            return

        self._dead_letter(entry_id, found[0][1], reason)

    def _dead_letter(self, entry_id: bytes, fields: dict, reason: str) -> None:
        """Keep a copy of an entry we cannot handle, then stop retrying it."""
        copy = {key: value for key, value in fields.items()}
        copy["original_id"] = entry_id
        copy["dead_reason"] = reason[:500]

        self._client.xadd(
            self._config.dead_letter_stream,
            copy,
            maxlen=DEAD_LETTER_MAXLEN,
            approximate=True,
        )

        logger.error(
            "entry %s moved to %s: %s",
            _text(entry_id),
            self._config.dead_letter_stream,
            reason,
        )

        self._ack(entry_id)


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value
