#!/usr/bin/env bash
# Public HTTPS access with a password (like the home-energy dashboard).
# Serves the mirror at https://<public-ip>.sslip.io behind a login, so you just
# open a link from the iPad or Tesla — no Termius, no port-forward.
#
# Run once:  ./scripts/07-webaccess.sh
# (or set the password non-interactively: WEB_PASSWORD='xxxx' ./scripts/07-webaccess.sh)
set -euo pipefail
cd "$(dirname "$0")/.."

USER_NAME="${WEB_USER:-billy}"
PW="${WEB_PASSWORD:-}"
if [ -z "$PW" ]; then
  read -rsp "Choose a dashboard password (letters/numbers, make it strong): " PW; echo
fi
[ -n "$PW" ] || { echo "No password given."; exit 1; }

echo "== detecting public IP =="
IP=$(curl -fsS --max-time 10 https://api.ipify.org || curl -fsS --max-time 10 ifconfig.me || true)
[ -n "$IP" ] || { echo "!! couldn't detect public IP"; exit 1; }
DOMAIN="$(echo "$IP" | tr '.' '-').sslip.io"
echo "   $IP  ->  https://$DOMAIN"

if ! command -v caddy >/dev/null 2>&1; then
  echo "== installing Caddy =="
  sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y caddy
fi

echo "== writing Caddy config =="
HASH=$(caddy hash-password --plaintext "$PW")
sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
${DOMAIN} {
    basicauth {
        ${USER_NAME} ${HASH}
    }
    reverse_proxy localhost:8000
}
EOF
sudo systemctl enable caddy
sudo systemctl restart caddy

echo "== opening host firewall for 80/443 =="
sudo iptables -I INPUT -p tcp --dport 80  -j ACCEPT 2>/dev/null || true
sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || true
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y iptables-persistent >/dev/null 2>&1 || true
sudo bash -c 'iptables-save > /etc/iptables/rules.v4' 2>/dev/null || true

cat <<EOF

==================================================================
 ONE step only you can do — open the ports in Oracle's console:

   Networking -> Virtual Cloud Networks -> (your VCN) ->
   Security Lists -> Default Security List -> Add Ingress Rules:
     - Source 0.0.0.0/0   TCP   Destination port 443
     - Source 0.0.0.0/0   TCP   Destination port 80

 Then wait ~1 min and open, from anything (iPad, Tesla):

     https://${DOMAIN}
     username: ${USER_NAME}
     password: (the one you just set)

 First load can take ~30s while the HTTPS certificate is issued.
==================================================================
EOF
