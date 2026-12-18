# health-service

Keeps the list of services to monitor (the "targets") and exposes it as a small REST API.
Targets are stored in PostgreSQL. A second process, the **checker**, probes the enabled
targets on their schedule and logs every change of state.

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
| GET | `/healthz` | Liveness: the process is running | 200 |
| GET | `/readyz` | Readiness: the database answers | 200 or 503 |

Errors are always JSON: `{"error": "<code>", "message": "..."}`.

| Status | When |
|---|---|
| 400 | The body is not a JSON object |
| 404 | The target does not exist |
| 409 | A target with this name already exists |
| 422 | A field is invalid, or `timeout_seconds` is greater than `interval_seconds` |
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
| `CHECK_MAX_WORKERS` | `10` | How many probes can run at the same time |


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

The current health is kept in memory only, so it starts again from `unknown` when the checker
restarts. It is stored in the database in a later step.

If the database is unreachable the checker logs an error and tries again on the next tick; it
keeps what it already knows.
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
| `app/models/` | Database tables (SQLAlchemy) |
| `app/views/` | Shape and validation of request and response data (Pydantic) |
| `app/controllers/` | HTTP routes (Flask blueprints) |
| `app/services/` | Business rules, no HTTP |
| `migrations/` | Alembic migrations |
| `app/checker/` | The checker process: state machine, probe, scheduler, `flask checker` command |
