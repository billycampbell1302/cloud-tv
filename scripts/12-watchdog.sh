#!/usr/bin/env bash
# Install the automatic portal watchdog: checks every 20 min and self-heals.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
USERNAME="$(whoami)"

echo "== installing cloud-tv-watchdog (every 20 min)"

sudo tee /etc/systemd/system/cloud-tv-watchdog.service >/dev/null <<EOF
[Unit]
Description=cloud-tv portal watchdog (self-heal)
After=docker.service

[Service]
Type=oneshot
User=$USERNAME
WorkingDirectory=$REPO
ExecStart=$REPO/scripts/watchdog.sh
EOF

sudo tee /etc/systemd/system/cloud-tv-watchdog.timer >/dev/null <<EOF
[Unit]
Description=Run cloud-tv portal watchdog periodically

[Timer]
OnBootSec=5min
OnUnitActiveSec=20min
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now cloud-tv-watchdog.timer
echo "== watchdog active. Next runs:"
systemctl list-timers cloud-tv-watchdog.timer --no-pager 2>/dev/null | head -3 || true
echo "   log: $REPO/watchdog.log"
