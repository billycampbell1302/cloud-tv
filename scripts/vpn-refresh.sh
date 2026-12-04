#!/usr/bin/env bash
# Keeps the Surfshark tunnel alive without anyone noticing:
#   * a healthy tunnel is left alone, always
#   * if it is stuck unhealthy for two checks in a row, restart it (moving to
#     an address Surfshark still lists, if ours has gone)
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

# A working tunnel is never touched. (Surfshark's name answers with a rotating
# handful of its London addresses, so "our address isn't in this answer" on its
# own means nothing, and restarting for it cut films and live TV mid-play.)
case "$health" in
  healthy|starting) rm -f "$STATE"; exit 0 ;;
  missing)
    DC="docker compose"; $DC version >/dev/null 2>&1 || DC="docker-compose"
    $DC up -d gluetun player >/dev/null 2>&1
    ./scripts/event.sh "VPN container was missing; started it"; exit 0 ;;
esac
[ "$health" = "unhealthy" ] || { rm -f "$STATE"; exit 0; }

n=$(( $(cat "$STATE" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$STATE"
[ "$n" -ge 2 ] || exit 0

# Broken for two checks in a row: if Surfshark no longer lists our address,
# move to one it does, then restart the tunnel.
if [ -n "$ips" ] && ! grep -qx "$cur" <<< "$ips"; then
  new=$(head -n1 <<< "$ips")
  owner=$(stat -c %U:%G "$ENV")
  sed -i "s/^WIREGUARD_ENDPOINT_IP=.*/WIREGUARD_ENDPOINT_IP=$new/" "$ENV"
  chown "$owner" "$ENV"; chmod 600 "$ENV"
  log "Surfshark $host no longer lists $cur; moving to $new"
  ./scripts/event.sh "VPN: Surfshark moved its London server; switched address"
fi
log "VPN unhealthy for $n checks; restarting the tunnel"
./scripts/event.sh "VPN wasn't working for 20 minutes; restarted it"
recreate
rm -f "$STATE"
