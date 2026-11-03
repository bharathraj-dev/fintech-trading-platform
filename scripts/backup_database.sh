#!/usr/bin/env bash
# Dump the platform database to a timestamped archive.
#
#   make backup                       # not wired yet - call the script directly
#   PRODUCTION=1 ./scripts/backup_database.sh
#
# Run this from the repository root, on the host that owns the stack. It uses
# `docker compose exec` because Postgres is not published to the host in a way anything
# else can reach, and it writes through a pipe so no temporary copy of the database ever
# lands on a disk outside the backup directory.
#
# What this is not: point-in-time recovery. A logical dump restores to the moment it was
# taken. If you need "restore to 03:41:12 yesterday", that is WAL archiving, which this
# stack does not do - see docs/deployment.md.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
POSTGRES_USER="${POSTGRES_USER:-fintech_app}"
POSTGRES_DB="${POSTGRES_DB:-fintech}"

COMPOSE=(docker compose -f docker-compose.yml)
if [[ "${PRODUCTION:-0}" == "1" ]]; then
    COMPOSE+=(-f docker-compose.prod.yml)
fi

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/northstar-${stamp}.dump"

# -Fc is the custom archive format: compressed, and restorable table by table.
# --no-owner/--no-privileges keep the archive portable to an environment whose role names
# differ, which is the usual case when you restore into staging to investigate a bug.
"${COMPOSE[@]}" exec -T postgres \
    pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
            --format=custom --no-owner --no-privileges > "$target"

# A truncated or empty dump is worse than no dump at all, because it looks like one and
# nobody finds out until it is needed. pg_dump writes the "PGDMP" magic first, so a
# header check plus a size floor catches the common failure: the container was up but the
# pipe died.
if [[ ! -s "$target" ]] || [[ "$(head -c 5 "$target")" != "PGDMP" ]]; then
    echo "backup failed: $target is not a valid pg_dump archive" >&2
    rm -f "$target"
    exit 1
fi

size="$(du -h "$target" | cut -f1)"
echo "wrote $target ($size)"

# Retention. Only our own archives are deleted: the pattern is anchored to the filename
# this script writes, so a stray file in BACKUP_DIR is never removed.
deleted="$(find "$BACKUP_DIR" -maxdepth 1 -name 'northstar-*.dump' -type f -mtime "+$RETENTION_DAYS" -print -delete | wc -l | tr -d ' ')"
echo "retention: removed ${deleted} archive(s) older than ${RETENTION_DAYS} days"
