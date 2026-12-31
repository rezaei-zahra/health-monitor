# Health Monitor

A small microservice system that watches the health of other services,
raises alerts, and can restart what is broken.

Status: work in progress. This repository is built step by step as a DevOps learning project.

## Run everything with Docker

```bash
cp .env.example .env # then edit it: set POSTGRES_PASSWORD and REDIS_PASSWORD (letters and digits)
cd services/gateway && python -m app.keytool myclient # prints a key and an API_KEYS entry
# put the entry in .env as API_KEYS=..., keep the key for your client
cd ../.. && make up # docker compose up -d --build --wait
