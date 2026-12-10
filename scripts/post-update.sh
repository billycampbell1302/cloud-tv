#!/usr/bin/env bash
# Runs after every auto-update pull. Installs/refreshes the box's helper jobs.
# Idempotent: only touches systemd when a unit actually changed.
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
OWNER="$(stat -c %U "$REPO")"
changed=0

install_unit() {   # name, content
  local name="$1" tmp
  tmp="$(mktemp)"; printf '%s\n' "$2" > "$tmp"
  if ! cmp -s "$tmp" "/etc/systemd/system/$name"; then
    sudo install -m 644 "$tmp" "/etc/systemd/system/$name"
    changed=1
    echo "installed $name"
  fi
  rm -f "$tmp"
}

# --- nightly backup of profiles, favourites, history and settings ------------
install_unit cloud-tv-backup.service "[Unit]
Description=cloud-tv nightly backup

[Service]
Type=oneshot
ExecStart=$REPO/scripts/backup.sh $OWNER"

install_unit cloud-tv-backup.timer "[Unit]
Description=cloud-tv nightly backup

[Timer]
OnCalendar=*-*-* 03:47:00
Persistent=true

[Install]
WantedBy=timers.target"

# --- VPN check: follow Surfshark if its server moves; revive a stuck tunnel ---
install_unit cloud-tv-vpn.service "[Unit]
Description=cloud-tv VPN check
After=docker.service

[Service]
Type=oneshot
WorkingDirectory=$REPO
ExecStart=$REPO/scripts/vpn-refresh.sh"

install_unit cloud-tv-vpn.timer "[Unit]
Description=cloud-tv VPN check every 10 minutes

[Timer]
OnBootSec=4min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target"

# --- look for updates every 5 minutes (was 15) -------------------------------
grep -q "OnUnitActiveSec=5min" /etc/systemd/system/cloud-tv-update.timer 2>/dev/null || new_timer=1
install_unit cloud-tv-update.timer "[Unit]
Description=Run cloud-tv self-update every 5 minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target"

if [ "$changed" = 1 ]; then
  sudo systemctl daemon-reload
fi
if [ "${new_timer:-0}" = 1 ]; then
  sudo systemctl restart cloud-tv-update.timer >/dev/null 2>&1 || true
fi
for t in cloud-tv-backup.timer cloud-tv-vpn.timer; do
  systemctl is-enabled --quiet "$t" 2>/dev/null || sudo systemctl enable --now "$t" >/dev/null 2>&1
done

# --- the Android probe must never sit on the plan's one stream ---------------
./scripts/probe-off.sh
exit 0
