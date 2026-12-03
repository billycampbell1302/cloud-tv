#!/usr/bin/env bash
# Connect ws-scrcpy's adb to the Redroid container, then serve the web UI.
set -e
: "${REDROID_HOST:=redroid}"
: "${REDROID_PORT:=5555}"

adb start-server
sleep 2
for i in $(seq 1 30); do
  if adb connect "${REDROID_HOST}:${REDROID_PORT}" | grep -qiE "connected|already"; then
    break
  fi
  echo "waiting for ${REDROID_HOST}:${REDROID_PORT} ... ($i)"
  sleep 2
done
adb devices
cd /app
exec npm start
