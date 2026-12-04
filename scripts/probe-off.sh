#!/usr/bin/env bash
# Keep the Android probe switched off unless a re-capture is running.
# Its TV apps resume the last channel when they start, which takes the plan's
# one stream and makes Cloud TV think the plan is in use somewhere else.
set -uo pipefail
cd "$(dirname "$0")/.."
LOCK=/tmp/cloud-tv-recapture.lock
if [ -e "$LOCK" ] && [ -n "$(find "$LOCK" -mmin -30 2>/dev/null)" ]; then
  exit 0   # a re-capture is using it right now
fi
running="$(docker ps --format '{{.Names}}' 2>/dev/null | grep -xE 'redroid|ws-scrcpy' | tr '\n' ' ')"
[ -z "$running" ] && exit 0
docker stop redroid ws-scrcpy >/dev/null 2>&1 || true
echo "[$(date '+%F %T')] stopped idle Android probe: $running"
./scripts/event.sh "Switched off the old Android box (it could hold your plan)"
exit 0
