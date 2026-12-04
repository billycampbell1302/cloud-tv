#!/usr/bin/env bash
# Checks the portal is still authenticating; if not, triggers self-heal.
# Run periodically by cloud-tv-watchdog.timer (installed by 12-watchdog.sh).
set -uo pipefail
cd "$(dirname "$0")/.."
LOGF="$PWD/watchdog.log"
log(){ echo "[$(date '+%F %T')] $*" >> "$LOGF"; }

check(){ curl -s -m 20 -o /dev/null -w '%{http_code}' http://127.0.0.1:8100/livecheck 2>/dev/null; }

# Require 3 consecutive failures (~40s) before healing, to ride out blips.
for i in 1 2 3; do
  code=$(check)
  if [ "$code" = "200" ]; then
    log "portal ok"
    ./scripts/probe-off.sh >> "$LOGF" 2>&1
    exit 0
  fi
  sleep 15
done

log "portal check failing (last code=$code) -> running self-heal"
./scripts/event.sh "TV service not answering; running automatic repair"
if ./scripts/11-recapture.sh auto >> "$LOGF" 2>&1; then
  log "self-heal succeeded"
  ./scripts/event.sh "Automatic repair worked"
else
  log "self-heal did NOT fix it (may need: ./scripts/11-recapture.sh assist)"
  ./scripts/event.sh "Automatic repair couldn't fix the TV service"
fi
