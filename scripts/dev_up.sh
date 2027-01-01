#!/usr/bin/env bash
# Local development start for openGRC.
# Starts PostgreSQL (pgvector) and Mailpit in Docker, applies migrations, seeds
# the demo data, registers the reminder schedule, then runs the background
# worker and the web app. Stop the web app with Ctrl+C; the worker is stopped too.
#
#   scripts/dev_up.sh      start everything
#   scripts/dev_down.sh    stop the worker and remove the containers
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
LOG_DIR="$ROOT/.local/logs"
PID_FILE="$ROOT/.local/qcluster.pid"

fail() { echo "error: $*" >&2; exit 1; }

[ -f .env ] || fail "create .env first: cp .env.example .env"
[ -x .venv/bin/python ] || fail "create the venv: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt"
.venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' \
  || fail "the venv must use Python 3.12"
command -v docker >/dev/null || fail "Docker is not installed or not running"

set -a; . ./.env; set +a
: "${POSTGRES_USER:?set POSTGRES_USER in .env}"
: "${POSTGRES_DB:?set POSTGRES_DB in .env}"
: "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}"
: "${SEED_USER_PASSWORD:?set SEED_USER_PASSWORD in .env}"
export DJANGO_DEBUG=1

ensure_container() {  # name image [docker run options...]
  local name="$1" image="$2"; shift 2
  if [ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || true)" = "true" ]; then
    echo "$name already running"
    return 0
  fi
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker run -d --name "$name" "$@" "$image" >/dev/null
  echo "started $name"
}

ensure_container opengrc-db pgvector/pgvector:pg16 \
  -p 5432:5432 -e POSTGRES_USER="$POSTGRES_USER" \
  -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e POSTGRES_DB="$POSTGRES_DB"
ensure_container mailpit axllent/mailpit -p 8025:8025 -p 1025:1025

for _ in $(seq 1 30); do
  docker exec opengrc-db pg_isready -U "$POSTGRES_USER" >/dev/null 2>&1 && break
  sleep 1
done
docker exec opengrc-db pg_isready -U "$POSTGRES_USER" >/dev/null 2>&1 \
  || fail "the database did not become ready"

mkdir -p "$LOG_DIR"
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py seed_demo --seed 42
.venv/bin/python manage.py schedule_reminders

.venv/bin/python manage.py qcluster >>"$LOG_DIR/qcluster.log" 2>&1 &
echo $! > "$PID_FILE"
trap 'kill "$(cat "$PID_FILE" 2>/dev/null)" 2>/dev/null || true; rm -f "$PID_FILE"' EXIT INT TERM

echo "Worker log:  $LOG_DIR/qcluster.log"
echo "App:         http://127.0.0.1:8000/login/"
echo "Mail inbox:  http://localhost:8025"
.venv/bin/python manage.py runserver
