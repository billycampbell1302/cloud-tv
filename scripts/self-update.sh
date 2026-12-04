#!/usr/bin/env bash
# Pull the latest code from GitHub and apply it.
# Safe to run on a timer: only rebuilds containers when the code actually changed.
# Your Android data (redroid-data/) and APKs (apks/) are git-ignored, so they're
# never touched by updates.
set -euo pipefail
cd "$(dirname "$0")/.."

before=$(git rev-parse HEAD 2>/dev/null || echo none)
git fetch --depth 1 origin main
git reset --hard origin/main
after=$(git rev-parse HEAD)
chmod +x bootstrap.sh scripts/*.sh scripts/*.py ws-scrcpy/entrypoint.sh 2>/dev/null || true

# Install/refresh the helper jobs (nightly backup, VPN check). Idempotent, cheap.
bash scripts/post-update.sh || echo "$(date -Is) post-update hook failed"

# Rebuild only when the running code differs from what was last built, and
# never while someone is watching (it would cut them off) - retry next run.
applied=$(cat .applied 2>/dev/null || echo "$before")
if [ "$applied" != "$after" ]; then
  if curl -fsS -m 5 http://127.0.0.1:8100/busy 2>/dev/null | grep -q '"busy": *true'; then
    echo "$(date -Is) ${after:0:7} is ready but something is playing; will apply afterwards"
    exit 0
  fi
  echo "$(date -Is) updating ${applied:0:7} -> ${after:0:7}; applying container changes"
  DC="docker compose"; sudo $DC version >/dev/null 2>&1 || DC="docker-compose"
  sudo $DC up -d --build
  echo "$after" > .applied
else
  echo "$(date -Is) already up to date (${after:0:7})"
fi
