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

# Tell the app's Status page what's running and what's waiting.
note() {   # running-commit
  printf '{"ready":"%s","running":"%s","checked":%s}\n' "${after:0:7}" "${1:0:7}" "$(date +%s)" \
    | sudo -n tee player-data/update.json >/dev/null 2>&1 || true
}

# Rebuild only when the running code differs from what was last built, and
# never while someone is watching (it would cut them off) - retry next run -
# unless "Install update now" was pressed on the Status page.
applied=$(cat .applied 2>/dev/null || echo "$before")
if [ "$applied" != "$after" ]; then
  if [ ! -e player-data/update-now ] && curl -fsS -m 5 http://127.0.0.1:8100/busy 2>/dev/null | grep -q '"busy": *true'; then
    echo "$(date -Is) ${after:0:7} is ready but something is playing; will apply afterwards"
    note "$applied"
    exit 0
  fi
  sudo -n rm -f player-data/update-now 2>/dev/null || rm -f player-data/update-now 2>/dev/null || true
  echo "$(date -Is) updating ${applied:0:7} -> ${after:0:7}; applying container changes"
  note "$applied"
  DC="docker compose"; sudo $DC version >/dev/null 2>&1 || DC="docker-compose"
  sudo $DC up -d --build
  echo "$after" > .applied
  ./scripts/event.sh "Updated to the latest version (${after:0:7})"
else
  echo "$(date -Is) already up to date (${after:0:7})"
  sudo -n rm -f player-data/update-now 2>/dev/null || true
fi
note "$after"
