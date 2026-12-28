# gateway

The only service clients talk to. It checks the API key, then forwards the request to
health-service and passes the answer back.

## What it does

- `Authorization: Bearer <key>` on every `/api/v1/...` request. Keys are stored only as SHA-256 hashes.
- Forwards only the published routes (`targets`, `targets/<id>`, `.../status`, `.../results`,
  `summary`, `incidents`). Everything else is a 404 from the gateway itself.
- Forwards only `Content-Type`, `Accept` and `X-Request-ID`. The key never reaches health-service.
- Gives every request an `X-Request-ID` (or keeps a safe one sent by the caller). The same id is
  in the logs of both services.
- `/healthz` (alive) and `/readyz` (health-service reachable). Neither needs a key.

## Configuration

| Variable                  | Default  | Meaning                                                      |
| ------------------------- | -------- | ------------------------------------------------------------ |
| `UPSTREAM_URL`            | required | Base URL of health-service, for example `http://localhost:5001` |
| `API_KEYS`                | required | `name:sha256hex`, separated by commas                        |
| `UPSTREAM_TIMEOUT_SECONDS` | `10`     | How long to wait for health-service (504 after that)         |
| `MAX_BODY_BYTES`          | `65536`  | Bigger request bodies get a 413                              |
| `LOG_LEVEL`               | `INFO`   | Python log level                                             |

## Create a key

```bash
cd services/gateway
python -m app.keytool alice
```

The key is shown once. Keep only the `alice:<sha256>` entry in `API_KEYS`.

## Run

```bash
cd services/gateway
UPSTREAM_URL=http://localhost:5001 API_KEYS=alice:<sha256> flask --app app run --port 8080
curl -H "Authorization: Bearer <key>" localhost:8080/api/v1/summary
```

## Test

```bash
cd services/gateway && pytest
```

## Known limits

No rate limiting yet. Keys are read at start-up and have no expiry. health-service itself has no
authentication: it must not be reachable from outside (the Compose network closes this later).
