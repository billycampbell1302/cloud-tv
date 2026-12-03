#!/usr/bin/env bash
# Decrypt the cloud Android's HTTPS to find the REAL stream URL the IPTV apps
# fetch. We have root on Redroid, so we can trust a MITM cert at the system
# level and read inside TLS.
#
#   ./scripts/08-capture.sh auto    # do it all (then play a channel when told)
#   ./scripts/08-capture.sh show    # print captured stream-like URLs again
#   ./scripts/08-capture.sh stop    # tear it down, back to normal
set -uo pipefail
cd "$(dirname "$0")/.."
NET=cloud-tv_default
CAPDIR="$PWD/capture"
CONF=/home/mitmproxy/.mitmproxy
A(){ adb -s localhost:5555 "$@"; }
ROOTSH(){ A shell "su 0 sh -c '$1'"; }

start(){
  mkdir -p "$CAPDIR"
  adb connect localhost:5555 >/dev/null 2>&1 || true

  echo "== starting mitmproxy =="
  sudo docker rm -f mitmproxy >/dev/null 2>&1 || true
  # no bind mount — avoids the image's volume-ownership dance
  sudo docker run -d --name mitmproxy --network "$NET" \
    mitmproxy/mitmproxy mitmdump --set block_global=false -w "$CONF/flows" >/dev/null

  echo "   waiting for CA..."
  ok=0
  for i in $(seq 1 25); do
    if sudo docker exec mitmproxy test -f "$CONF/mitmproxy-ca-cert.pem" 2>/dev/null; then ok=1; break; fi
    sleep 1
  done
  if [ "$ok" != 1 ]; then echo "!! CA not ready. logs:"; sudo docker logs mitmproxy 2>&1 | tail -15; exit 1; fi
  sudo docker cp mitmproxy:"$CONF/mitmproxy-ca-cert.pem" "$CAPDIR/mitmproxy-ca-cert.pem" >/dev/null
  sudo chown "$(id -u):$(id -g)" "$CAPDIR/mitmproxy-ca-cert.pem"

  MITM_IP=$(sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' mitmproxy)
  echo "   mitmproxy at $MITM_IP:8080"

  echo "== installing CA into Android SYSTEM store =="
  HASH=$(openssl x509 -inform PEM -subject_hash_old -in "$CAPDIR/mitmproxy-ca-cert.pem" -noout)
  cp "$CAPDIR/mitmproxy-ca-cert.pem" "$CAPDIR/$HASH.0"
  A root >/dev/null 2>&1 || true; sleep 2; adb connect localhost:5555 >/dev/null 2>&1 || true
  A push "$CAPDIR/$HASH.0" "/data/local/tmp/$HASH.0" >/dev/null
  ROOTSH "mkdir -m 700 /data/local/tmp/cacerts 2>/dev/null; cp /system/etc/security/cacerts/* /data/local/tmp/cacerts/ 2>/dev/null; cp /data/local/tmp/$HASH.0 /data/local/tmp/cacerts/; mount -t tmpfs tmpfs /system/etc/security/cacerts; cp /data/local/tmp/cacerts/* /system/etc/security/cacerts/; chmod 644 /system/etc/security/cacerts/*; chown root:root /system/etc/security/cacerts/*; chcon u:object_r:system_security_cacerts_file:s0 /system/etc/security/cacerts/* 2>/dev/null; echo CA-installed" 2>&1 | tail -1

  echo "== routing Android through mitmproxy =="
  ROOTSH "settings put global http_proxy ${MITM_IP}:8080" 2>&1 | tail -1
}

pull_flows(){ sudo docker cp mitmproxy:"$CONF/flows" "$CAPDIR/flows" >/dev/null 2>&1 || true; sudo chown "$(id -u):$(id -g)" "$CAPDIR/flows" 2>/dev/null || true; }

show(){
  pull_flows
  [ -f "$CAPDIR/flows" ] || { echo "no capture yet"; exit 0; }
  echo "== stream-like URLs =="
  tr -c '[:print:]' '\n' < "$CAPDIR/flows" | grep -aoE 'https?://[^"'"'"' <>]+' \
    | grep -aiE 'm3u8|\.ts([?/]|$)|get\.php|player_api|/live/|/movie/|/series/|/stream|\.mpd|token=|auth' \
    | grep -aivE 'google|gstatic|schemas\.android|crashlytics|firebase' | sort -u | head -60
  echo
  echo "== all hosts contacted =="
  tr -c '[:print:]' '\n' < "$CAPDIR/flows" | grep -aoE 'https?://[^/"'"'"' <>]+' | sort | uniq -c | sort -rn | head -20
}

stop(){
  adb connect localhost:5555 >/dev/null 2>&1 || true
  ROOTSH "settings delete global http_proxy" 2>/dev/null || true
  ROOTSH "settings put global http_proxy :0" 2>/dev/null || true
  sudo docker rm -f mitmproxy >/dev/null 2>&1 || true
  echo "Proxy removed, mitmproxy stopped. Android is back to normal."
}

auto(){
  start
  echo "== launching Purple =="
  A shell "su 0 am force-stop com.purple.globemain.player" >/dev/null 2>&1 || true
  sleep 1
  A shell "monkey -p com.purple.globemain.player -c android.intent.category.LAUNCHER 1" >/dev/null 2>&1 || true
  echo
  echo ">>>>>  In the mirror, PLAY A CHANNEL NOW.  Capturing for 50 seconds...  <<<<<"
  for i in $(seq 50 -1 1); do printf "\r   %2ds left " "$i"; sleep 1; done
  echo; echo
  show
}

case "${1:-}" in
  auto)  auto ;;
  start) start ;;
  show)  show ;;
  stop)  stop ;;
  *) echo "usage: $0 {auto|start|show|stop}" ;;
esac
