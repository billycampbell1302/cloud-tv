#!/usr/bin/env bash
# Keeps the Surfshark tunnel alive without anyone noticing:
#   * if Surfshark moves the London server to a new address, follow it
#   * if the tunnel is stuck unhealthy for two checks in a row, restart it
# Runs every 10 minutes (cloud-tv-vpn.timer).
set -uo pipefail
cd "$(dirname "$0")/.."
ENV=${CT_VPN_ENV:-/etc/cloud-tv/vpn.env}
STATE=${CT_VPN_STATE:-/run/cloud-tv-vpn-unhealthy}
log(){ echo "$(date -Is) $*"; }
[ -f "$ENV" ] || exit 0

host=$(sed -n 's/^X_ENDPOINT_HOST=//p' "$ENV")
cur=$(sed -n 's/^WIREGUARD_ENDPOINT_IP=//p' "$ENV")
[ -n "$host" ] && [ -n "$cur" ] || exit 0

ips=$(getent ahostsv4 "$host" | awk '{print $1}' | sort -u)
health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' gluetun 2>/dev/null || echo missing)

recreate() {
  DC="docker compose"; $DC version >/dev/null 2>&1 || DC="docker-compose"
  $DC up -d --force-recreate gluetun player
}

# Surfshark changed address: only act if our IP is no longer one of theirs
if [ -n "$ips" ] && ! grep -qx "$cur" <<< "$ips"; then
  new=$(head -n1 <<< "$ips")
  owner=$(stat -c %U:%G "$ENV")
  sed -i "s/^WIREGUARD_ENDPOINT_IP=.*/WIREGUARD_ENDPOINT_IP=$new/" "$ENV"
  chown "$owner" "$ENV"; chmod 600 "$ENV"
  log "Surfshark $host moved $cur -> $new; reconnecting"
  recreate
  rm -f "$STATE"
  exit 0
fi

if [ "$health" = "unhealthy" ]; then
  n=$(( $(cat "$STATE" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$STATE"
  if [ "$n" -ge 2 ]; then
    log "VPN unhealthy for $n checks; restarting the tunnel"
    recreate
    rm -f "$STATE"
  fi
else
  rm -f "$STATE"
fi
