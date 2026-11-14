#!/usr/bin/env bash
# Dump the platform database to a timestamped archive.
#
#   make backup
#   PRODUCTION=1 make backup
#   BACKUP_REMOTE=r2:northstar-backups PRODUCTION=1 make backup
#
# Run this from the repository root, on the host that owns the stack. It uses
# `docker compose exec` because Postgres is not published to the host in a way anything
# else can reach, and it writes through a pipe so no temporary copy of the database ever
# lands on a disk outside the backup directory.
#
# With BACKUP_REMOTE set, the archive is also pushed to that rclone remote. A backup that
# exists only on the disk it protects is not a backup: the host failing is exactly the
# case the archive exists for. Cloudflare R2 and Backblaze B2 both have a free tier that
# fits this comfortably - see docs/free-tier-deployment.md.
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

# Offsite copy. Failing here is deliberate: a cron job that silently stops copying offsite
# looks identical to a healthy one until the host is gone. If the remote is set and the
# copy cannot happen, the run must be loud.
if [[ -n "${BACKUP_REMOTE:-}" ]]; then
    if ! command -v rclone >/dev/null 2>&1; then
        echo "offsite copy failed: BACKUP_REMOTE is set but rclone is not installed" >&2
        exit 1
    fi
    rclone copy "$target" "$BACKUP_REMOTE"
    echo "copied $target to $BACKUP_REMOTE"
fi

# Retention. Only our own archives are deleted: the pattern is anchored to the filename
# this script writes, so a stray file in BACKUP_DIR is never removed.
deleted="$(find "$BACKUP_DIR" -maxdepth 1 -name 'northstar-*.dump' -type f -mtime "+$RETENTION_DAYS" -print -delete | wc -l | tr -d ' ')"
echo "retention: removed ${deleted} archive(s) older than ${RETENTION_DAYS} days"
