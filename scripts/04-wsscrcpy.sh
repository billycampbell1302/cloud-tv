#!/usr/bin/env bash
# Phase 3: build and start the web mirror (ws-scrcpy).
set -euo pipefail
cd "$(dirname "$0")/.."

DC="docker compose"; sudo $DC version >/dev/null 2>&1 || DC="docker-compose"

echo "== building ws-scrcpy (first build takes several minutes) =="
sudo $DC build ws-scrcpy

echo "== starting ws-scrcpy =="
sudo $DC up -d ws-scrcpy
sleep 6
sudo $DC ps

echo
echo "ws-scrcpy is on port 8000 of this server."
echo "Port 8000 is NOT open to the public internet (Oracle firewall) — that's"
echo "intentional. Reach it one of two ways:"
echo
echo "  A) Quick local test from your iPad (Termius port-forward):"
echo "     add a Port Forwarding rule: local 8000 -> localhost:8000, then open"
echo "     http://localhost:8000 in the iPad browser."
echo
echo "  B) Proper access from anywhere: run Phase 4 (Tailscale) next, then open"
echo "     http://<tailscale-ip>:8000"
echo
echo "When it loads you should see a device tile — tap it to view & control Android."
echo "If the page is blank or shows no device: ./scripts/status.sh  and send to Claude."
