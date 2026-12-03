#!/usr/bin/env bash
# Phase 2: install every APK found in apks/ into the cloud Android.
set -euo pipefail
cd "$(dirname "$0")/.."

adb connect localhost:5555 >/dev/null 2>&1 || true

shopt -s nullglob
apks=(apks/*.apk)
if [ ${#apks[@]} -eq 0 ]; then
  echo "No .apk files in apks/."
  echo "Upload your IBO and Purple APKs there first (see apks/README.md), then re-run."
  exit 1
fi

for a in "${apks[@]}"; do
  echo "== installing $a =="
  adb -s localhost:5555 install -r -g "$a" || echo "!! failed: $a"
done

echo
echo "== installed packages (yours should appear here) =="
adb -s localhost:5555 shell pm list packages -3 | tr -d '\r'
echo
echo "Phase 2 done. Next: ./scripts/04-wsscrcpy.sh  (then open the app in the browser)"
