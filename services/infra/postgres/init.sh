#!/bin/sh
set -eu
# Bootstrap roles once on an empty database. Values come from runtime environment.
psql --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv core_password POSTGRES_CORE_PASSWORD
\getenv migration_password POSTGRES_MIGRATION_PASSWORD
CREATE ROLE ai_core LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'core_password';
CREATE ROLE ai_migration LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'migration_password';
ALTER DATABASE ai_app OWNER TO ai_migration;
REVOKE CONNECT ON DATABASE ai_app FROM PUBLIC;
GRANT CONNECT ON DATABASE ai_app TO ai_core;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
