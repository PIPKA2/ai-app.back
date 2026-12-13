#!/bin/sh
set -eu
# Hex/base64url bootstrap values only; no interpolation of Redis directives.
case "${REDIS_PASSWORD:-}" in
    ''|*[!a-zA-Z0-9_-]*) echo 'Invalid Redis bootstrap password' >&2; exit 1;;
esac
[ "${#REDIS_PASSWORD}" -ge 32 ] || exit 1
# Supply configuration over stdin; never persist an application credential file.
printf '%s\n' 'bind 0.0.0.0' 'protected-mode yes' 'dir /data' \
    'appendonly yes' 'appendfsync everysec' 'maxmemory-policy noeviction' \
    'maxmemory 256mb' "requirepass $REDIS_PASSWORD" | redis-server - &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid"' TERM INT
wait "$pid"
