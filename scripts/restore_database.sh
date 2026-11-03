#!/usr/bin/env bash
# Restore a dump produced by scripts/backup_database.sh.
#
#   ./scripts/restore_database.sh backups/northstar-20261103T024500Z.dump
#   FORCE=1 ./scripts/restore_database.sh <archive>     # no prompt, for automation
#
# This is destructive: --clean drops the existing objects before recreating them. It
# stops the application services first, because restoring underneath running services
# means they hold connections to tables that are being dropped and their in-memory state
# (the order book block, most importantly) describes a database that no longer exists.
set -euo pipefail

archive="${1:-}"
if [[ -z "$archive" ]]; then
    echo "usage: $0 <archive.dump>" >&2
    exit 2
fi
if [[ ! -f "$archive" ]]; then
    echo "no such archive: $archive" >&2
    exit 2
fi

POSTGRES_USER="${POSTGRES_USER:-fintech_app}"
POSTGRES_DB="${POSTGRES_DB:-fintech}"

COMPOSE=(docker compose -f docker-compose.yml)
if [[ "${PRODUCTION:-0}" == "1" ]]; then
    COMPOSE+=(-f docker-compose.prod.yml)
fi

# Every writer has to be down: the matching engine, settlement and the reconcilers all
# write on their own schedule, and any of them landing a row mid-restore produces a
# database that is neither the old one nor the new one.
APP_SERVICES=(
    matching-engine settlement-service order-service wallet-service ledger-service
    portfolio-service risk-service ticker-service market-service dashboard-service
    agent-service user-service frontend nginx
)

if [[ "${FORCE:-0}" != "1" ]]; then
    echo "About to replace the contents of '${POSTGRES_DB}' with ${archive}."
    echo "Every order, balance and ledger entry written since that dump will be lost."
    read -r -p "Type 'restore' to continue: " confirmation
    if [[ "$confirmation" != "restore" ]]; then
        echo "aborted" >&2
        exit 1
    fi
fi

"${COMPOSE[@]}" stop "${APP_SERVICES[@]}"

# --if-exists turns a missing object into a no-op instead of a cascade of errors, and
# --no-owner/--no-privileges matches how the archive was written.
"${COMPOSE[@]}" exec -T postgres \
    pg_restore --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
               --clean --if-exists --no-owner --no-privileges < "$archive"

# Migrations run once on the way back up (the database-migrations service is a dependency
# of every app service), so a dump taken before a schema change is brought forward here
# rather than failing later at request time.
"${COMPOSE[@]}" up -d

echo "restored ${archive}; services restarted"
