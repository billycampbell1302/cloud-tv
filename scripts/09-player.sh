#!/usr/bin/env bash
# =============================================================================
# 09-player.sh  —  stand up the native HLS player + always-on VPN
#
#   * Writes /etc/cloud-tv/iptv.env  (portal + login)   — auto-filled from the
#       last capture if available, else prompted.
#   * Writes /etc/cloud-tv/vpn.env   (Surfshark WireGuard) — key prompted once.
#   * Points Caddy at the player and brings up the gluetun+player stack.
#
# Secrets live only in /etc/cloud-tv (chmod 600) — never in the git repo.
# Re-runnable: skips prompts for anything already configured.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
CONF=/etc/cloud-tv
IPTV_ENV="$CONF/iptv.env"
VPN_ENV="$CONF/vpn.env"

# Surfshark UK-London peer (public values; private key is prompted separately).
WG_PUBKEY_DEFAULT="iBJRXLZwXuWWrOZE1ZrAXEKMgV/z0WjG0Tks5rnWLBI="
WG_ENDPOINT_HOST_DEFAULT="uk-lon.prod.surfshark.com"
WG_PORT_DEFAULT="51820"
WG_ADDR_DEFAULT="10.14.0.2/16"

sudo mkdir -p "$CONF"

# ----------------------------------------------------------------- IPTV creds
if [ -f "$IPTV_ENV" ] && sudo grep -q '^IPTV_PORTAL=' "$IPTV_ENV"; then
  echo "== IPTV login already configured ($IPTV_ENV) — leaving it."
else
  PORTAL=""; USER=""; PASS=""
  if [ -f "$REPO/capture/flows" ]; then
    echo "== trying to auto-extract your login from the last capture..."
    if OUT=$(python3 "$REPO/scripts/parse-creds.py" "$REPO/capture/flows" 2>/dev/null); then
      eval "$OUT"
      echo "   found portal: $PORTAL  user: $USER"
    fi
  fi
  if [ -z "${PORTAL:-}" ]; then
    read -rp "IPTV portal URL (e.g. http://stream2boxer.com): " PORTAL
    read -rp "IPTV username: " USER
    read -rp "IPTV password: " PASS
  fi
  sudo tee "$IPTV_ENV" >/dev/null <<EOF
IPTV_PORTAL=$PORTAL
IPTV_USER=$USER
IPTV_PASS=$PASS
EOF
  sudo chmod 600 "$IPTV_ENV"
  echo "   wrote $IPTV_ENV"
fi

# ------------------------------------------------------------------ VPN creds
if [ -f "$VPN_ENV" ] && sudo grep -q '^WIREGUARD_PRIVATE_KEY=.' "$VPN_ENV"; then
  echo "== VPN already configured ($VPN_ENV) — leaving it."
else
  echo "== Surfshark WireGuard setup"
  read -rp "WireGuard private key (from your Surfshark manual config): " WGKEY
  WGPUB="${WG_PUBKEY:-$WG_PUBKEY_DEFAULT}"
  WGHOST="${WG_ENDPOINT_HOST:-$WG_ENDPOINT_HOST_DEFAULT}"
  echo "   resolving $WGHOST ..."
  WGIP="$(getent hosts "$WGHOST" | awk '{print $1; exit}')"
  [ -z "$WGIP" ] && WGIP="$(nslookup "$WGHOST" 2>/dev/null | awk '/^Address: /{print $2; exit}')"
  if [ -z "$WGIP" ]; then echo "!! could not resolve $WGHOST"; exit 1; fi
  echo "   endpoint $WGHOST -> $WGIP:$WG_PORT_DEFAULT"
  sudo tee "$VPN_ENV" >/dev/null <<EOF
VPN_SERVICE_PROVIDER=custom
VPN_TYPE=wireguard
WIREGUARD_PRIVATE_KEY=$WGKEY
WIREGUARD_PUBLIC_KEY=$WGPUB
WIREGUARD_ENDPOINT_IP=$WGIP
WIREGUARD_ENDPOINT_PORT=$WG_PORT_DEFAULT
WIREGUARD_ADDRESSES=$WG_ADDR_DEFAULT
# --- security hardening ---
DOT=on
DNS_KEEP_NAMESERVER=off
FIREWALL=on
BLOCK_MALICIOUS=off
VPN_PORT_FORWARDING=off
# record the endpoint host so a re-resolve script can refresh the IP later:
X_ENDPOINT_HOST=$WGHOST
EOF
  sudo chmod 600 "$VPN_ENV"
  echo "   wrote $VPN_ENV"
fi

# -------------------------------------------------------------- point Caddy
if [ -f /etc/caddy/Caddyfile ] && sudo grep -q 'localhost:8000' /etc/caddy/Caddyfile; then
  echo "== repointing Caddy from the old mirror (8000) to the player (8100)"
  sudo sed -i 's/localhost:8000/localhost:8100/' /etc/caddy/Caddyfile
  sudo systemctl reload caddy || sudo systemctl restart caddy || true
else
  echo "== Caddy already points at the player (or run 07-webaccess.sh first)"
fi

# ------------------------------------------------------------- bring it up
# docker compose reads the env_files as THIS user, so they must be owned by it
# (kept at 600 — still private, just not root-only).
sudo chown "$(id -un)":"$(id -gn)" "$IPTV_ENV" "$VPN_ENV" 2>/dev/null || true

echo "== building & starting gluetun (VPN) + player"
docker compose up -d --build gluetun player

echo "== waiting for the VPN tunnel..."
for i in $(seq 1 30); do
  if docker logs gluetun 2>&1 | grep -qiE 'wireguard is up|initialization sequence completed'; then
    echo "   VPN up."; break
  fi
  sleep 2
done

echo "== checking the player..."
sleep 3
if curl -fsS http://127.0.0.1:8100/healthz >/dev/null 2>&1; then
  echo "   player healthy."
else
  echo "   player not answering yet — check: docker logs player"
fi
echo "== verifying the portal authenticates through the VPN..."
curl -s http://127.0.0.1:8100/livecheck || true
echo

IP=$(curl -s -m 8 ifconfig.me 2>/dev/null || echo "<your sslip domain>")
echo
echo "=============================================================="
echo " Done. Open your link (same one as before), e.g.:"
echo "    https://${IP//./-}.sslip.io"
echo " Log in with billy + your dashboard password."
echo " On iPad/iPhone: Share -> Add to Home Screen for the app feel."
echo "=============================================================="
