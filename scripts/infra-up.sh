#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for key in POSTGRES_BOOTSTRAP_PASSWORD POSTGRES_CORE_PASSWORD POSTGRES_MIGRATION_PASSWORD \
    REDIS_AUTH_PASSWORD REDIS_RUNTIME_PASSWORD RABBITMQ_PASSWORD CLICKHOUSE_PASSWORD S3_SECRET_KEY; do
    value=$(printenv "$key") || { echo "Missing runtime setting: $key" >&2; exit 1; }
    case "$value" in ''|*[!a-zA-Z0-9_-]*) echo "Invalid bootstrap setting: $key" >&2; exit 1;; esac
    [ "${#value}" -ge 32 ] || { echo "Short bootstrap setting: $key" >&2; exit 1; }
    unset value
done
[ "$REDIS_AUTH_PASSWORD" != "$REDIS_RUNTIME_PASSWORD" ] || { echo 'Redis passwords must differ' >&2; exit 1; }
docker compose --env-file /dev/null config --quiet
docker network inspect generation-network >/dev/null 2>&1 || docker network create generation-network
docker compose --env-file /dev/null up -d postgres redis-auth redis-runtime rabbitmq clickhouse minio
