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
chmod +x bootstrap.sh scripts/*.sh ws-scrcpy/entrypoint.sh 2>/dev/null || true

if [ "$before" != "$after" ]; then
  echo "$(date -Is) updated ${before:0:7} -> ${after:0:7}; applying container changes"
  DC="docker compose"; sudo $DC version >/dev/null 2>&1 || DC="docker-compose"
  sudo $DC up -d --build
else
  echo "$(date -Is) already up to date (${after:0:7})"
fi
