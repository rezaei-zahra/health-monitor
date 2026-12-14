# sample-target

A tiny web service whose health you can change on demand. Health Monitor uses it as
something to watch: you break it with one `curl` and see if the monitor notices.

**For testing only.** If `CONTROL_TOKEN` is not set, anyone who can reach the service
can change its behaviour or kill it.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/healthz` | Is the process alive? Always `200`. Used by Docker. |
| GET | `/health` | The health that gets monitored. Returns the configured status after the configured delay. |
| GET | `/control` | Show the current status and delay. |
| POST | `/control` | Change them: `{"status": 503, "delay_ms": 2000}`. Both fields are optional. |
| POST | `/control/reset` | Go back to the starting values. |
| POST | `/crash` | Kill the process after about 0.2 seconds. |

## Settings

All settings are environment variables. Invalid values stop the service at startup.

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8000` | Port to listen on. |
| `SERVICE_NAME` | `sample-target` | Name shown in `/health` and in logs. |
| `INITIAL_STATUS` | `200` | Status code `/health` returns at start (100 to 599). |
| `INITIAL_DELAY_MS` | `0` | Delay before `/health` answers at start (0 to 60000). |
| `CONTROL_TOKEN` | empty | If set, `/control...` and `/crash` need the header `X-Control-Token`. |
| `CRASH_KILLS_PARENT` | `false` (`true` in the Docker image) | Make `/crash` also kill the gunicorn master, so a container really stops. |
| `LOG_LEVEL` | `INFO` | Log level. |

## Run it

With Docker:

```bash
docker build -t sample-target tools/sample-target
docker run -d --name st --restart unless-stopped -p 8000:8000 sample-target
curl -i localhost:8000/health
```

Without Docker:

```bash
cd tools/sample-target
pip install -r requirements.txt
gunicorn --bind 127.0.0.1:8000 --workers 1 --threads 4 'app:create_app()'
```

## Try breaking it

```bash
# return 503
curl -X POST localhost:8000/control -H 'Content-Type: application/json' -d '{"status": 503}'

# answer slowly
curl -X POST localhost:8000/control -H 'Content-Type: application/json' -d '{"delay_ms": 3000}'

# back to normal
curl -X POST localhost:8000/control/reset

# crash it (Docker restarts it because of --restart unless-stopped)
curl -X POST localhost:8000/crash
```

If you set `CONTROL_TOKEN`, add `-H 'X-Control-Token: <your token>'` to the control and crash calls.

## Tests

```bash
cd tools/sample-target
pytest
```

## Why one worker?

The current behaviour is kept in memory. With two gunicorn workers, each would have its
own copy, and a change sent to one would not reach the other. So the service runs one
worker with four threads.
