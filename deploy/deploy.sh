#!/usr/bin/env bash
# Sync the repo to the server and restart the backend. Safe to run from any directory:
# it always syncs the repo root (running rsync --delete from a subfolder wipes /opt/yoga/backend).
set -euo pipefail
SERVER="${SERVER:-root@47.112.204.239}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
test -f "$ROOT/backend/app/main.py" || { echo "repo root not found: $ROOT" >&2; exit 1; }
cd "$ROOT"
rsync -avz --delete --exclude .git --exclude .venv --exclude node_modules --exclude .next \
  --exclude backend/data --exclude backend/.env --exclude 'firmware/**/config.h' \
  ./ "$SERVER":/opt/yoga/
ssh "$SERVER" "chown -R yoga:yoga /opt/yoga/backend && systemctl restart yoga-backend && sleep 2 && systemctl is-active yoga-backend"
