#!/usr/bin/env bash
# =============================================================================
# 13-login.sh  —  switch to "log in once per device"
#
# Replaces Caddy's password prompt (which asks every visit) with the app's own
# cookie login: enter the password once on each device and it stays signed in
# for a year. Re-run any time to change the password.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
CONF=/etc/cloud-tv
UI_ENV="$CONF/ui.env"

read -rsp "Choose your Cloud TV password: " P1; echo
read -rsp "Type it again: " P2; echo
[ "$P1" = "$P2" ] || { echo "!! passwords didn't match"; exit 1; }
[ -n "$P1" ] || { echo "!! empty password"; exit 1; }

SECRET="$(openssl rand -hex 32)"
sudo mkdir -p "$CONF"
sudo tee "$UI_ENV" >/dev/null <<EOF
UI_PASS=$P1
UI_SECRET=$SECRET
EOF
sudo chmod 600 "$UI_ENV"
sudo chown "$(id -un)":"$(id -gn)" "$UI_ENV"
echo "== saved login to $UI_ENV"

# Drop Caddy's basic-auth prompt; the app now handles sign-in.
DOMAIN="$(grep -oE '[0-9-]+\.sslip\.io' /etc/caddy/Caddyfile | head -1 || true)"
if [ -n "$DOMAIN" ]; then
  echo "== removing the old every-visit password prompt from Caddy ($DOMAIN)"
  sudo cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak.$(date +%s)
  sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
$DOMAIN {
  encode gzip
  reverse_proxy localhost:8100
}
EOF
  sudo systemctl reload caddy || sudo systemctl restart caddy
fi

echo "== restarting the player"
docker compose up -d --build player
echo
echo "Done. Open https://$DOMAIN — sign in once per device and you're in for a year."
