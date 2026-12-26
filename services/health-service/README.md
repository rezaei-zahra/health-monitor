# health-service

Keeps the list of services to monitor (the "targets") and exposes it as a small REST API.
Targets are stored in PostgreSQL. A second process, the **checker**, probes the enabled
targets on their schedule, logs every change of state, and stores what it finds: every
result, the current health of each target, and the periods when a target was down (incidents).
The API can then answer "what is the status?".

It is one codebase that runs as two processes: the API (`flask run`) and the checker
(`flask checker run`).

## Endpoints

| Method | Path | What it does | Success |
|---|---|---|---|
| POST | `/targets` | Create a target | 201 |
| GET | `/targets` | List targets, sorted by name | 200 |
| GET | `/targets/<id>` | Get one target | 200 |
| PATCH | `/targets/<id>` | Change some fields of a target | 200 |
| DELETE | `/targets/<id>` | Delete a target | 204 |
| GET | `/summary` | How many targets are up, degraded, down, unknown | 200 |
| GET | `/targets/<id>/status` | State, last probe, uptime and open incident of one target | 200 |
| GET | `/targets/<id>/results` | The latest probe results of one target, newest first | 200 |
| GET | `/incidents` | Periods when a target was down | 200 |
| GET | `/healthz` | Liveness: the process is running | 200 |
| GET | `/readyz` | Readiness: the database answers | 200 or 503 |

Errors are always JSON: `{"error": "<code>", "message": "..."}`.

| Status | When |
|---|---|
| 400 | The body is not a JSON object |
| 404 | The target does not exist |
| 409 | A target with this name already exists |
| 422 | A field or a query parameter is invalid, `timeout_seconds` is greater than `interval_seconds`, or the `url` points at an address that is not allowed (see below) |
| 503 | The database is not reachable |

### Target fields

| Field | Type | Default | Rule |
|---|---|---|---|
| `name` | string | required | 1 to 100 characters, unique |
| `url` | string | required | `http://` or `https://` with a host |
| `interval_seconds` | integer | 30 | 5 to 3600 |
| `timeout_seconds` | integer | 5 | 1 to 60, not greater than `interval_seconds` |
| `expected_status` | integer | 200 | 100 to 599 |
| `enabled` | boolean | true | |

Numbers and booleans must have the right JSON type: `"30"` and `true` are not accepted for an
integer field. Unknown fields are rejected.

## Configuration

All settings come from environment variables.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | required | For example `postgresql://health:secret@localhost:5432/health` |
| `LOG_LEVEL` | `INFO` | Python log level |
| `CHECK_FAILURE_THRESHOLD` | `3` | Failed probes in a row before a target is `down` |
| `CHECK_RECOVERY_THRESHOLD` | `2` | Successful probes in a row before a `down` target is `up` again |
| `CHECK_TICK_SECONDS` | `1.0` | How often the checker looks for targets that are due |
| `TARGET_ALLOWED_NETWORKS` | empty | Private networks the checker may probe, comma-separated, for example `10.0.0.0/8,127.0.0.0/8`. Empty means public addresses only |

The service stops at startup with a clear message if `DATABASE_URL` is missing.

## Run it

From the repository root, start the database and load the settings:

```bash
cp .env.example .env        # then edit the password
docker compose up -d db
cd services/health-service
set -a; . ../../.env; set +a
```

Create the tables, then start the development server:

```bash
flask --app app db upgrade
flask --app app run --port 5001
```

Try it:

```bash
curl -i -X POST localhost:5001/targets -H 'Content-Type: application/json' \
  -d '{"name": "sample", "url": "http://localhost:8000/health"}'
curl localhost:5001/targets
curl localhost:5001/readyz
```
## The checker

```bash
flask --app app checker run          # run until Ctrl+C or SIGTERM
flask --app app checker run --once   # probe every target one time and exit
```

Each probe is an HTTP `GET` to the target's `url` that does not follow redirects. It is a
success when the status equals `expected_status` before `timeout_seconds` pass.

| State | Meaning |
|---|---|
| `unknown` | Not probed yet |
| `up` | The last probe succeeded |
| `degraded` | Failing, but fewer than `CHECK_FAILURE_THRESHOLD` times in a row |
| `down` | Failed `CHECK_FAILURE_THRESHOLD` times in a row; stays down until `CHECK_RECOVERY_THRESHOLD` successes in a row |

Normal probes are logged at `DEBUG`. A change of state is logged at `INFO` (better) or
`WARNING` (worse):

```text
WARNING app.checker state_change target=sample ok=False latency_ms=3 error=expected status 200, got 503 from=up to=degraded
```

The checker stores three things:

| Table | What it holds |
|---|---|
| `check_results` | One row per probe: time, success, status code, latency, error |
| `target_health` | The current state of each target. A restarted checker reads it and carries on, so a `down` target is not called `unknown` again |
| `incidents` | A row for each period of `down`. `ended_at` is empty while the target is still down; there is at most one open incident per target |

An incident starts when a target is declared `down` and ends with its first `up`. The checker
looks at the state, not only at the change, so an incident that was missed by a failed write
is opened by the next result.

If the database is unreachable the checker logs an error and tries again on the next tick; it
keeps what it already knows. If it is unreachable when the checker *starts*, the checker stops
with an error instead of starting with a wrong picture.

Results are never deleted yet. At one probe every 30 seconds that is 2,880 rows per target
per day.

## Which addresses a target may have

The checker sends requests to URLs that users register. Without a rule, a user could make the
service request internal addresses for them, for example the cloud metadata service that hands
out credentials. This is called SSRF (server-side request forgery).

| Address | Allowed? |
|---|---|
| Public addresses | Yes |
| Private, loopback and similar (`10.x`, `192.168.x`, `127.x`, `::1`, `fc00::/7`, `100.64.0.0/10`) | Only inside `TARGET_ALLOWED_NETWORKS` |
| Link-local (`169.254.0.0/16`, `fe80::/10`, which includes the metadata service), multicast, unspecified, reserved, and the Alibaba and AWS IPv6 metadata addresses | Never, whatever the configuration says |

The rule is applied twice:

1. **When a target is registered or its `url` changes** (`POST` and `PATCH /targets`). A URL with a
   forbidden address, `localhost`, or a `user:password@` part is a 422. This is quick feedback
   only. A name such as `example.com` cannot be judged without DNS, so it is accepted here.
2. **Every time the checker probes.** The name is resolved, every answer must be allowed, and the
   request is sent to the address that was checked, not to the name again, so a DNS answer that
   changes between the check and the connection does not help an attacker. The certificate of an
   https target is still verified against its name. A blocked target is stored as a failed probe
   with the error `BlockedTargetError`.

`TARGET_ALLOWED_NETWORKS` is checked at start-up: a typo, or a network that covers a never-allowed
range such as `169.254.0.0/16` or `0.0.0.0/0`, stops the service with an error.

For local development the sample-target runs on `localhost`, so `.env.example` sets
`TARGET_ALLOWED_NETWORKS=127.0.0.0/8`. In production list only the networks you monitor.

Limits of this protection:

- The checker connects directly. `HTTP_PROXY` and similar variables are ignored.
- It tries only the first resolved address, with no fallback to the next one.
- A DNS lookup has no time limit of its own and uses one of the `CHECK_MAX_WORKERS` threads.
- The probe reads the whole response body, so a hostile target can send a lot of data.
- Redirects are not followed. If you turn that on, each hop is still checked by the guard.
- A target that is not reachable still tells its owner something (`ConnectError` or
  `timeout` or a status), so an allowed network can be scanned. Keep the list short.

## Status endpoints

| Endpoint | Query parameters | Default and limits |
|---|---|---|
| `GET /targets/<id>/status` | `window_hours` | 24, from 1 to 720. The window for `checks`, `uptime_percent` and `avg_latency_ms` |
| `GET /targets/<id>/results` | `limit` | 50, from 1 to 500 |
| `GET /incidents` | `status`, `target_id`, `limit` | `status` is `open`, `closed` or `all` (default `all`); `limit` 50, from 1 to 200 |

Unknown parameters and out-of-range values are a 422. A target that does not exist is a 404.
A paused (disabled) target is not counted in `/summary`, but an incident that was open when
it was paused stays open until the target is probed again.

```text
GET /summary
{
  "generated_at": "2026-12-19T12:14:10.376993Z",
  "open_incidents": 1,
  "targets": {"degraded": 0, "disabled": 0, "down": 1, "total": 1, "unknown": 0, "up": 0}
}
```


## Database migrations

```bash
flask --app app db migrate -m "describe the change"   # write a new migration from the models
flask --app app db upgrade                            # apply migrations
flask --app app db downgrade                          # undo the last one
```

Read every generated migration before you commit it. A test fails if a model changes and
its migration is missing.

## Tests

```bash
pytest                                                # in-memory SQLite, nothing to install
TEST_DATABASE_URL=postgresql://health:secret@localhost:5432/health_test pytest   # real PostgreSQL
```

The tests delete every table in the database they use. Never point `TEST_DATABASE_URL` at
data you want to keep.

## Layout

| Folder | Role |
|---|---|
| `app/models/` | Database tables (SQLAlchemy): targets, check results, target health, incidents |
| `app/views/` | Shape and validation of request and response data (Pydantic) |
| `app/controllers/` | HTTP routes (Flask blueprints) |
| `app/services/` | Business rules, no HTTP |
| `migrations/` | Alembic migrations |
| `app/checker/` | The checker process: state machine, probe, guard, scheduler, recorder, `flask checker` command |
| `app/security/` | Which addresses we may connect to (`ssrf.py`), with no HTTP and no database |
