#!/bin/sh
# Brings the database up to date before serving. Seeding skips guides that have not changed.
set -e
if [ "$1" = "serve" ]; then
  alembic upgrade head
  launchpad seed
  exec launchpad serve --host 0.0.0.0 --port "${PORT:-8000}"
fi
exec launchpad "$@"
