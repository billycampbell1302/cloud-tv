#!/usr/bin/env bash
# Phase 1a: Docker + the kernel module Android needs (binder).
set -euo pipefail

echo "== updating apt =="
sudo apt-get update -y

echo "== installing Docker =="
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$USER" || true

echo "== installing kernel modules-extra (contains binder) =="
sudo apt-get install -y "linux-modules-extra-$(uname -r)" || {
  echo "!! Could not install linux-modules-extra-$(uname -r)."
  echo "   Run: uname -r   and tell Claude the exact kernel version."
}

echo "== loading the binder module =="
sudo modprobe binder_linux devices="binder,hwbinder,vndbinder" || {
  echo "!! modprobe binder_linux failed."
  echo "   This is the step most likely to need a tweak on Oracle's kernel."
  echo "   Run 'dmesg | tail -20' and send the output to Claude."
  exit 1
}

echo "== making it load on every boot =="
echo "binder_linux" | sudo tee /etc/modules-load.d/binder.conf >/dev/null
echo 'options binder_linux devices="binder,hwbinder,vndbinder"' | sudo tee /etc/modprobe.d/binder.conf >/dev/null

echo
echo "== check =="
if ls /dev/binder* >/dev/null 2>&1 || [ -d /dev/binderfs ]; then
  echo "OK  binder is present:"
  ls -la /dev/binder* 2>/dev/null || ls -la /dev/binderfs 2>/dev/null || true
  echo
  echo "Phase 1a done. Next: ./scripts/02-redroid.sh"
  echo "(You may need to log out/in once for the docker group to apply —"
  echo " or just prefix docker commands with sudo for now.)"
else
  echo "!! binder devices not visible yet. Send 'dmesg | tail -20' to Claude."
  exit 1
fi
