#!/usr/bin/env bash
# Phase 4: tunnel so your iPad/phone (and the Tesla) can reach the mirror.
set -euo pipefail

echo "== installing Tailscale =="
curl -fsSL https://tailscale.com/install.sh | sudo sh

echo "== bringing Tailscale up (this prints a login link — open it) =="
sudo tailscale up

echo
echo "This server's Tailscale IP:"
tailscale ip -4 || true
echo
echo "NEXT:"
echo " - Install the Tailscale app on your iPad/phone, log in with the SAME account."
echo " - Open  http://<the-ip-above>:8000  in the browser. Done — private & secure."
echo
echo "FOR THE TESLA (can't run Tailscale) — expose a public URL with Funnel:"
echo "     sudo tailscale funnel 8000"
echo "   gives an https://<name>.ts.net link the Tesla browser can open."
echo "   WARNING: that URL is PUBLIC and ws-scrcpy has no password. Anyone with"
echo "   the link could control the Android. Tell Claude first — we add a login"
echo "   gate before turning Funnel on."
