#!/usr/bin/env bash

# Checks that the running Compose stack really has the safety settings we asked for.
# Run it after `docker compose up -d`: tools/check-stack.sh
# (If you started the stack with extra -f / --env-file options, set COMPOSE_FILE / COMPOSE_ENV_FILES.)

set -u

failures=0

docker compose ps -q >/dev/null 2>&1 || {
    echo "docker compose cannot read the project (is .env in place?)" >&2
    exit 2
}

ok() {
    printf ' ok %s\n' "$1"
}

fail() {
    printf ' FAIL %s\n' "$1"
    failures=$((failures + 1))
}

check() {
    # check "description" command...
    local what=$1
    shift

    if "$@" >/dev/null 2>&1; then
        ok "$what"
    else
        fail "$what"
    fi
}

container() {
    docker compose ps -q "$1"
}

echo "Our services: not root, read-only, no capabilities, limits"

for svc in health-api checker relay gateway notifier; do
    id=$(container "$svc")

    [ -n "$id" ] || {
        fail "$svc is not running"
        continue
    }

    user=$(docker exec "$id" id -u)

    if [ "$user" != "0" ]; then
        ok "$svc runs as uid $user"
    else
        fail "$svc runs as root"
    fi

    if [ "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$id")" = true ]; then
        ok "$svc: read-only root"
    else
        fail "$svc: root is writable"
    fi

    if [ "$(docker inspect -f '{{.HostConfig.CapDrop}}' "$id")" = "[ALL]" ]; then
        ok "$svc: all capabilities dropped"
    else
        fail "$svc: capabilities not dropped"
    fi

    if docker inspect -f '{{.HostConfig.SecurityOpt}}' "$id" | grep -q no-new-privileges; then
        ok "$svc: no-new-privileges"
    else
        fail "$svc: no-new-privileges missing"
    fi

    if [ "$(docker inspect -f '{{.HostConfig.Memory}}' "$id")" != 0 ]; then
        ok "$svc: memory limit"
    else
        fail "$svc: no memory limit"
    fi

    check "$svc: can write to /tmp (control)" \
        docker exec "$id" python -c "open('/tmp/x', 'w').close()"
    check "$svc: cannot write to its own code" \
        bash -c "! docker exec $id python -c \"open('/srv/x', 'w').close()\""
done

echo "Ports: only the gateway is open to the host"

for svc in db redis health-api checker relay notifier; do
    id=$(container "$svc")
    ports=$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$id" | grep -c HostPort || true)

    if [ "$ports" = 0 ]; then
        ok "$svc publishes no port"
    else
        fail "$svc publishes a port"
    fi
done

gw=$(container gateway)

if docker inspect -f '{{json .NetworkSettings.Ports}}' "$gw" | grep -q '"HostIp":"127.0.0.1"'; then
    ok "gateway listens on 127.0.0.1 only"
else
    fail "gateway is open to other machines"
fi

echo "Networks: who cannot reach whom"

# reach CONTAINER HOST PORT: can this container open a TCP connection? (uses the Python in the image)
reach() {
    docker exec "$1" python -c \
        "import socket,sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3)" \
        "$2" "$3"
}

# Each "cannot" test has a matching "can" test, so a broken test method cannot pass by accident.
check "gateway can reach health-api (control)" reach "$gw" health-api 5001
check "health-api can reach the database (control)" reach "$(container health-api)" db 5432
check "gateway cannot reach the database" \
    bash -c "! docker exec $gw python -c \"import socket; socket.create_connection(('db', 5432), 3)\""
check "gateway cannot reach redis" \
    bash -c "! docker exec $gw python -c \"import socket; socket.create_connection(('redis', 6379), 3)\""
check "health-api has no way to the internet" \
    bash -c "! docker exec $(container health-api) python -c \"import socket; socket.create_connection(('1.1.1.1', 443), 3)\""
check "the checker can write to /tmp (control)" \
    docker exec "$(container checker)" sh -c 'touch /tmp/x'

echo

if [ "$failures" = 0 ]; then
    echo "All checks passed."
else
    echo "$failures check(s) failed."
    exit 1
fi
