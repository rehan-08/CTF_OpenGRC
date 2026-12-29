#!/usr/bin/env bash
# Stops the background worker and removes the local containers.
# The database is not kept: the next scripts/dev_up.sh migrates and reseeds it.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [ -f .local/qcluster.pid ]; then
  kill "$(cat .local/qcluster.pid)" 2>/dev/null || true
  rm -f .local/qcluster.pid
fi
docker rm -f opengrc-db mailpit >/dev/null 2>&1 || true
echo "Stopped. Run scripts/dev_up.sh to start again."
