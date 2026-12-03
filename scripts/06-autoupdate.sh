#!/usr/bin/env bash
# Phase 5: make the box auto-pull from GitHub every 15 minutes.
# Run this ONCE. After that, any change Claude pushes to the repo lands here
# automatically within ~15 min — you never SSH in again.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "== installing systemd service + timer =="
sudo tee /etc/systemd/system/cloud-tv-update.service >/dev/null <<EOF
[Unit]
Description=cloud-tv self-update from GitHub
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
User=$USER
WorkingDirectory=$REPO_DIR
ExecStart=$REPO_DIR/scripts/self-update.sh
EOF

sudo tee /etc/systemd/system/cloud-tv-update.timer >/dev/null <<EOF
[Unit]
Description=Run cloud-tv self-update every 15 minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=15min
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now cloud-tv-update.timer

echo
echo "Done. This box now checks GitHub every 15 min and applies updates itself."
echo "See it run:   systemctl list-timers cloud-tv-update.timer"
echo "Last run log: journalctl -u cloud-tv-update.service -n 20 --no-pager"
echo "Force one now: sudo systemctl start cloud-tv-update.service"
