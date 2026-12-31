# The base image is an argument so a mirror or a pinned digest can be used without editing this file.
ARG BASE_IMAGE=python:3.12-slim

# --- Stage 1: build the virtual environment -------------------------------------------------
FROM ${BASE_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build

# Only requirements.txt first: this layer stays cached until the dependencies change.
COPY requirements.txt .
RUN pip install -r requirements.txt

# --- Stage 2: the image that runs -------------------------------------------------------------
FROM ${BASE_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    FLASK_APP=app \
    PORT=5001

# A user that cannot log in. The files stay owned by root, so the program cannot change its own code.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser

COPY --from=builder /opt/venv /opt/venv

WORKDIR /srv
COPY app ./app
COPY migrations ./migrations
COPY healthcheck.py ./

USER 10001

EXPOSE 5001

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "healthcheck.py"]

# "exec" makes gunicorn process 1, so it receives SIGTERM from "docker stop" and stops cleanly.
# --worker-tmp-dir /dev/shm: gunicorn writes small heartbeat files; this works with a read-only root.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers ${WEB_CONCURRENCY:-2} --threads 4 --worker-tmp-dir /dev/shm --timeout 30 --access-logfile - 'app:create_app()'"]
