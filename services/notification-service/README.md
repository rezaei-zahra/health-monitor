# notification-service

Reads the health events that health-service puts on a Redis Stream and sends a message (email,
Telegram or both) when a target goes down or comes back.

## What it does

- Reads the stream through a **consumer group**, so several copies can share the work and each
  event goes to one of them.
- Sends a message only for `-> down` (when the target was not down before) and for `down -> up`.
  Every other event is acknowledged without a message.
- **At-least-once**: an entry is acknowledged only after every channel worked. A crash in between
  can give a duplicate message, never a lost one. A memory of sent messages (per event and
  channel, kept `DEDUP_TTL_SECONDS`) keeps duplicates rare.
- A temporary failure (server busy, network) leaves the entry waiting; it is tried again after
  `RETRY_AFTER_SECONDS`, up to `MAX_ATTEMPTS` times.
- A permanent failure (wrong password, wrong chat id), a broken entry, or too many attempts moves
  the entry to the dead-letter stream (`<EVENTS_STREAM>-dead`) with the reason, so nothing
  disappears quietly.
- `/healthz` (alive) and `/readyz` (Redis reachable).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `REDIS_URL` | required | Same Redis as health-service |
| `SMTP_HOST`, `SMTP_FROM`, `EMAIL_TO` | none | Email channel; all three or none. `EMAIL_TO` may hold several addresses |
| `SMTP_PORT` / `SMTP_SECURITY` | `587` / `starttls` | `starttls`, `ssl` or `none` |
| `SMTP_USER`, `SMTP_PASSWORD` | none | Both or none |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | none | Telegram channel; both or none |
| `EVENTS_STREAM` | `health-events` | Must match health-service |
| `DEAD_LETTER_STREAM` | `<EVENTS_STREAM>-dead` | Where failed entries go |
| `CONSUMER_GROUP` | `notification-service` | Copies with the same group share the work |
| `CONSUMER_NAME` | host name | Must be different for every copy |
| `BATCH_SIZE` | `10` | Entries per read |
| `READ_BLOCK_SECONDS` | `5` | How long a read waits for new entries |
| `MAX_ATTEMPTS` | `5` | Tries before an entry is dead-lettered |
| `RETRY_AFTER_SECONDS` | `30` | Wait before a failed entry is tried again |
| `DEDUP_TTL_SECONDS` | `604800` | How long sent messages are remembered |
| `LOG_LEVEL` | `INFO` | Python log level |

At least one channel is required. Secrets (Redis URL, SMTP password, Telegram token) never appear
in logs or error messages.

## Run

```bash
cd services/notification-service
export REDIS_URL=redis://localhost:6379/0 TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=...
flask --app app notifier run # keeps running; Ctrl+C or SIGTERM stops it cleanly
flask --app app notifier run --once # handle what is waiting now, then exit
flask --app app run --port 8082 # only the /healthz and /readyz endpoints
```

## Look at the dead letters

```bash
redis-cli XRANGE health-events-dead - +
```

Each entry has the original fields plus `original_id` and `dead_reason`.

## Test

```bash
cd services/notification-service && pytest # Redis tests are skipped
TEST_REDIS_URL=redis://localhost:6379/15 pytest # all tests (uses db 15)
```

## Known limits

- After a retry a message can arrive later than a newer one (a "down" after the "recovered").
- The memory of sent messages expires; a very late retry can send a duplicate.
- The retry wait is fixed (no growing back-off).
- If the stream is trimmed (`MAXLEN ~`) while entries are still waiting, those entries are lost;
  a warning is logged.
- No Dockerfile or Compose service yet (next lesson).
