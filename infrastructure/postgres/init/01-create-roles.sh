#!/bin/bash

set -euo pipefail

: "${POSTGRES_PASSWORD:?Administrator password is required}"
: "${OPSPILOT_POSTGRES_MIGRATOR_PASSWORD:?Migrator password is required}"
: "${OPSPILOT_POSTGRES_APP_PASSWORD:?Application password is required}"

if [[ "$POSTGRES_PASSWORD" == "$OPSPILOT_POSTGRES_MIGRATOR_PASSWORD" ||
      "$POSTGRES_PASSWORD" == "$OPSPILOT_POSTGRES_APP_PASSWORD" ||
      "$OPSPILOT_POSTGRES_MIGRATOR_PASSWORD" == "$OPSPILOT_POSTGRES_APP_PASSWORD" ]]; then
    echo "PostgreSQL role passwords must be distinct" >&2
    exit 1
fi

PGPASSWORD="$POSTGRES_PASSWORD" psql \
    -X \
    --host=/var/run/postgresql \
    --username="$POSTGRES_USER" \
    --dbname="$POSTGRES_DB" \
    --no-password \
    --set=ON_ERROR_STOP=1 <<'SQL'

\getenv migrator_password OPSPILOT_POSTGRES_MIGRATOR_PASSWORD
\getenv app_password OPSPILOT_POSTGRES_APP_PASSWORD

BEGIN;

SET password_encryption = 'scram-sha-256';

CREATE ROLE opspilot_migrator
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS
    PASSWORD :'migrator_password';

CREATE ROLE opspilot_app
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS
    PASSWORD :'app_password';

REVOKE ALL PRIVILEGES ON DATABASE opspilot FROM PUBLIC;

GRANT CONNECT ON DATABASE opspilot
    TO opspilot_migrator, opspilot_app;

REVOKE ALL PRIVILEGES ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA opspilot AUTHORIZATION opspilot_migrator;
CREATE SCHEMA opspilot_migrations
    AUTHORIZATION opspilot_migrator;

REVOKE ALL ON SCHEMA opspilot_migrations FROM PUBLIC;

REVOKE ALL ON SCHEMA opspilot_migrations FROM opspilot_app;

REVOKE ALL PRIVILEGES ON SCHEMA opspilot FROM PUBLIC;

GRANT USAGE ON SCHEMA opspilot TO opspilot_app;

ALTER DEFAULT PRIVILEGES
    FOR ROLE opspilot_migrator
    IN SCHEMA opspilot
    GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLES TO opspilot_app;

ALTER DEFAULT PRIVILEGES
    FOR ROLE opspilot_migrator
    IN SCHEMA opspilot
    GRANT USAGE
    ON SEQUENCES TO opspilot_app;

ALTER ROLE opspilot_migrator
    IN DATABASE opspilot
    SET search_path TO opspilot;

ALTER ROLE opspilot_app
    IN DATABASE opspilot
    SET search_path TO opspilot;

COMMIT;

SQL

echo "PostgreSQL role initialization completed successfully"