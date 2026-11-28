#!/bin/sh
# One-shot migration job used by the `migrate` compose service.
# Postgres readiness is guaranteed by the compose healthcheck; this script
# simply applies Alembic migrations and exits with a clear status.
set -e

echo "[init_db] applying Alembic migrations to $DATABASE_URL ..."
alembic upgrade head
echo "[init_db] migrations applied OK"
