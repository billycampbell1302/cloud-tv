#!/usr/bin/env bash
# Phase 1a: Docker + binder (via binderfs, which this Oracle kernel uses).
set -euo pipefail

echo "== updating apt =="
sudo apt-get update -y

echo "== installing Docker =="
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$USER" || true

echo "== ensuring binder_linux loads on boot =="
echo "binder_linux" | sudo tee /etc/modules-load.d/binder.conf >/dev/null
sudo modprobe binder_linux 2>/dev/null || true

echo "== installing binderfs mount service (persists across reboots) =="
# This kernel ships binder as a module WITH binderfs, and
# CONFIG_ANDROID_BINDER_DEVICES is empty, so devices only appear once
# binderfs is mounted. Do it on every boot, before Docker starts.
sudo tee /etc/systemd/system/binderfs.service >/dev/null <<'EOF'
[Unit]
Description=Mount binderfs for Android (Redroid)
DefaultDependencies=no
After=systemd-modules-load.service
Before=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStartPre=-/sbin/modprobe binder_linux
ExecStartPre=/bin/mkdir -p /dev/binderfs
ExecStart=/bin/mount -t binder binder /dev/binderfs
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable binderfs.service

echo "== mounting binderfs now =="
if ! mountpoint -q /dev/binderfs; then
  sudo mkdir -p /dev/binderfs
  sudo mount -t binder binder /dev/binderfs
fi

echo
echo "== check =="
if [ -e /dev/binderfs/binder-control ]; then
  echo "OK  binderfs mounted:"
  ls -la /dev/binderfs
  echo
  echo "Phase 1a done. Next: ./scripts/02-redroid.sh"
  echo "(Prefix docker commands with sudo for now, or log out/in for the group.)"
else
  echo "!! binderfs not available. Send 'sudo dmesg | tail -20' to Claude."
  exit 1
fi
