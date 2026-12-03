#!/usr/bin/env bash
# Phase 1b: start the cloud Android (Redroid) and wait for it to boot.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== installing adb on the host (for control/apk install) =="
command -v adb >/dev/null 2>&1 || sudo apt-get install -y adb

DC="docker compose"
sudo $DC version >/dev/null 2>&1 || DC="docker-compose"

echo "== starting Redroid container only =="
sudo $DC up -d redroid

echo "== connecting adb =="
sleep 5
adb connect localhost:5555 || true

echo "== waiting for Android to finish booting (can take 1-3 min) =="
for i in $(seq 1 60); do
  booted=$(adb -s localhost:5555 shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
  if [ "$booted" = "1" ]; then
    echo "OK  Android booted."
    adb -s localhost:5555 shell getprop ro.build.version.release | tr -d '\r' | sed 's/^/Android version: /'
    echo
    echo "Phase 1b done. Next: put APKs in apks/ then run ./scripts/03-apks.sh"
    exit 0
  fi
  echo "  ...booting ($i/60)"
  sleep 5
done

echo "!! Android did not report booted in time."
echo "   Check: sudo docker compose logs --tail 40 redroid"
exit 1
