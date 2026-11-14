# Postgres plus pgBackRest.
#
# The base image is unchanged in every other respect: same server binaries, same entrypoint,
# same PGDATA. The only addition is the backup tool that makes point-in-time recovery
# possible, which `docker-compose.hardening.yml` then enables with an archive_command.
#
# It is a separate image rather than a change to `postgres:16.4-alpine` so the ordinary
# stack keeps pulling the official image, and so a backup-tool problem cannot take the
# database down.
FROM postgres:16.4-alpine

RUN apk add --no-cache pgbackrest

# pgBackRest writes nothing into PGDATA; it streams WAL segments to the repository and
# keeps its state in the spool directory.
RUN mkdir -p /var/spool/pgbackrest && chown postgres:postgres /var/spool/pgbackrest

COPY pgbackrest.conf /etc/pgbackrest/pgbackrest.conf
RUN chmod 0644 /etc/pgbackrest/pgbackrest.conf