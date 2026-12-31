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
    FLASK_APP=app

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser

COPY --from=builder /opt/venv /opt/venv

WORKDIR /srv
COPY app ./app

USER 10001

# This service is a worker, not a web server: it listens on no port, so there is no EXPOSE and no
# HTTP healthcheck. Compose restarts it if the process dies (restart policy).
CMD ["flask", "notifier", "run"]
