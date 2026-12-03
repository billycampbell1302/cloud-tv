#!/usr/bin/env bash
# Quick health check of the whole stack.
set -uo pipefail
cd "$(dirname "$0")/.."

DC="docker compose"; sudo $DC version >/dev/null 2>&1 || DC="docker-compose"
echo "== containers =="
sudo $DC ps
echo
echo "== android =="
adb connect localhost:5555 >/dev/null 2>&1 || true
booted=$(adb -s localhost:5555 shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
echo "booted: ${booted:-unknown}"
adb -s localhost:5555 shell pm list packages -3 2>/dev/null | tr -d '\r'
echo
if command -v tailscale >/dev/null 2>&1; then
  echo -n "tailscale ip: "; tailscale ip -4 2>/dev/null || echo "(not up)"
fi
