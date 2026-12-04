#!/usr/bin/env bash
# =============================================================================
# 11-recapture.sh  —  self-heal when the provider rotates the portal domain.
#
# Boots the Android probe, re-captures the live portal+login via mitmproxy,
# validates it THROUGH the VPN, writes it into the player, restarts, and shuts
# the probe back down. Safe to run by hand or from the watchdog.
#
#   ./scripts/11-recapture.sh          # fully automatic
#   ./scripts/11-recapture.sh assist   # you tap "play" once in the mirror
#
# Never clobbers a working login: the old creds are backed up and restored if
# the freshly-captured ones don't authenticate.
# =============================================================================
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
CONF=/etc/cloud-tv
IPTV_ENV="$CONF/iptv.env"
MODE="${1:-auto}"
LOG(){ echo "[$(date '+%F %T')] $*"; }

A(){ adb -s localhost:5555 "$@"; }

LOG "self-heal starting (mode=$MODE)"
touch /tmp/cloud-tv-recapture.lock          # tells probe-off.sh to leave the probe alone
trap 'rm -f /tmp/cloud-tv-recapture.lock' EXIT

# 1) bring up the probe --------------------------------------------------------
LOG "starting Android probe (redroid + ws-scrcpy)"
docker compose --profile probe up -d redroid ws-scrcpy >/dev/null 2>&1

command -v adb >/dev/null 2>&1 || sudo apt-get install -y android-tools-adb >/dev/null 2>&1 || true
adb connect localhost:5555 >/dev/null 2>&1 || true

LOG "waiting for Android to finish booting..."
for i in $(seq 1 60); do
  bc=$(A shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
  [ "$bc" = "1" ] && break
  sleep 2
done

# 2) capture -------------------------------------------------------------------
./scripts/08-capture.sh start

LOG "launching apps to force re-auth"
for PKG in com.purple.globemain.player com.ibostore.ibopro; do
  A shell "su 0 am force-stop $PKG" >/dev/null 2>&1 || true
  A shell "monkey -p $PKG -c android.intent.category.LAUNCHER 1" >/dev/null 2>&1 || true
  sleep 6
  # blind nudge into playback (many IPTV apps auto-resume the last channel;
  # these taps help trigger a /live/USER/PASS/ID.m3u8 request)
  for _ in 1 2 3; do A shell input keyevent 23 >/dev/null 2>&1 || true; sleep 2; done
done

if [ "$MODE" = "assist" ]; then
  echo ">>> Open the mirror and PLAY A CHANNEL now. Capturing 45s... <<<"
fi
LOG "capturing 50s"
sleep 50
./scripts/08-capture.sh stop >/dev/null 2>&1 || true

# 3) parse ---------------------------------------------------------------------
if ! OUT=$(python3 "$REPO/scripts/parse-creds.py" "$REPO/capture/flows" 2>/dev/null); then
  LOG "FAILED: could not extract portal/login from capture."
  LOG "try: ./scripts/11-recapture.sh assist   (and tap play once in the mirror)"
  docker compose --profile probe stop redroid ws-scrcpy >/dev/null 2>&1 || true
  exit 2
fi
eval "$OUT"   # PORTAL / USER / PASS
LOG "captured portal=$PORTAL user=$USER"

# 4) apply + validate THROUGH the VPN -----------------------------------------
TS=$(date +%s)
sudo cp -a "$IPTV_ENV" "$IPTV_ENV.bak.$TS" 2>/dev/null || true
sudo tee "$IPTV_ENV" >/dev/null <<EOF
IPTV_PORTAL=$PORTAL
IPTV_USER=$USER
IPTV_PASS=$PASS
EOF
sudo chmod 600 "$IPTV_ENV"
sudo chown "$(id -un)":"$(id -gn)" "$IPTV_ENV" 2>/dev/null || true

LOG "restarting player with new creds"
docker compose up -d player >/dev/null 2>&1
sleep 6

OKJSON=$(curl -s -m 20 http://127.0.0.1:8100/livecheck || echo '{}')
if echo "$OKJSON" | grep -q '"ok": *true'; then
  LOG "HEALED ✓  $OKJSON"
  docker compose --profile probe stop redroid ws-scrcpy >/dev/null 2>&1 || true
  exit 0
else
  LOG "validation FAILED ($OKJSON) — restoring previous creds"
  if [ -f "$IPTV_ENV.bak.$TS" ]; then sudo cp -a "$IPTV_ENV.bak.$TS" "$IPTV_ENV"; fi
  docker compose up -d player >/dev/null 2>&1
  docker compose --profile probe stop redroid ws-scrcpy >/dev/null 2>&1 || true
  exit 3
fi
