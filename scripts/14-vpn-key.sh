#!/usr/bin/env bash
# Swap in a new Surfshark WireGuard key (e.g. after it was shared somewhere).
# Get one at: Surfshark website -> VPN -> Manual setup -> Desktop or mobile ->
# WireGuard -> "I don't have a key pair" -> generate -> copy the PRIVATE key.
#   ./scripts/14-vpn-key.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ENV=/etc/cloud-tv/vpn.env
[ -f "$ENV" ] || { echo "No VPN set up yet - run ./scripts/09-player.sh"; exit 1; }
read -rsp "New Surfshark WireGuard private key: " KEY; echo
[[ "$KEY" =~ ^[A-Za-z0-9+/]{42,44}=?$ ]] || { echo "!! That doesn't look like a WireGuard key (44 characters ending in =)."; exit 1; }
sudo cp -a "$ENV" "$ENV.bak.$(date +%s)"
sudo sed -i "s|^WIREGUARD_PRIVATE_KEY=.*|WIREGUARD_PRIVATE_KEY=$KEY|" "$ENV"
sudo chown "$(id -un)":"$(id -gn)" "$ENV"; sudo chmod 600 "$ENV"
echo "== reconnecting the VPN with the new key"
docker compose up -d --force-recreate gluetun player
for i in $(seq 1 30); do
  s=$(docker inspect -f '{{.State.Health.Status}}' gluetun 2>/dev/null || true)
  [ "$s" = "healthy" ] && break; sleep 2
done
echo "   tunnel: ${s:-unknown}"
sleep 3
curl -s -m 20 http://127.0.0.1:8100/livecheck; echo
echo "Done. If it says ok:true, you can delete the old key in Surfshark."
