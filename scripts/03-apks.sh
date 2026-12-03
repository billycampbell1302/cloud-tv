#!/usr/bin/env bash
# Phase 2: auto-download APKs from Downloader codes (apks/codes.txt) and install
# them into the cloud Android. Also installs any *.apk you placed in apks/.
set -uo pipefail
cd "$(dirname "$0")/.."

adb connect localhost:5555 >/dev/null 2>&1 || true

is_apk () {                 # 0 if $1 looks like an APK (zip magic "PK")
  [ -s "$1" ] || return 1
  [ "$(head -c 2 "$1" 2>/dev/null)" = "PK" ]
}

download_code () {          # $1=name  $2..=codes to try in order
  local name="$1"; shift
  local out="apks/${name}.apk"
  if is_apk "$out"; then echo "  $name: already have it"; return 0; fi
  for code in "$@"; do
    echo "  $name: trying code $code ..."
    curl -fsSL -A "Mozilla/5.0" --max-time 120 -o "$out" "https://aftv.news/${code}" || true
    if is_apk "$out"; then echo "  $name: downloaded OK (code $code)"; return 0; fi
  done
  echo "  !! $name: no code produced a valid APK"; rm -f "$out"; return 1
}

echo "== downloading APKs from codes.txt =="
if [ -f apks/codes.txt ]; then
  while read -r name codes; do
    [ -z "${name:-}" ] && continue
    case "$name" in \#*) continue ;; esac
    # shellcheck disable=SC2086
    download_code "$name" $codes || true
  done < apks/codes.txt
fi

echo
echo "== installing all APKs in apks/ =="
shopt -s nullglob
apks=(apks/*.apk)
if [ ${#apks[@]} -eq 0 ]; then
  echo "No APKs to install. Check apks/codes.txt, or upload a .apk into apks/."
  exit 1
fi
for a in "${apks[@]}"; do
  echo "-- installing $a"
  adb -s localhost:5555 install -r -g "$a" || echo "  !! failed: $a"
done

echo
echo "== installed user apps =="
adb -s localhost:5555 shell pm list packages -3 | tr -d '\r'
echo
echo "Phase 2 done. Next: ./scripts/04-wsscrcpy.sh"
