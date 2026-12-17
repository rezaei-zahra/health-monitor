# health-service

Keeps the list of services to monitor (the "targets") and exposes it as a small REST API.
Targets are stored in PostgreSQL. This service does not probe anything yet.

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
