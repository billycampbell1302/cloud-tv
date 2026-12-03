#!/usr/bin/env bash
# Phase 2: auto-download APKs from Downloader codes (apks/codes.txt) and install
# them. Resolves aftv.news code -> (JS page) -> tinyurl -> real APK host.
# Also installs any *.apk you placed in apks/ manually.
set -uo pipefail
cd "$(dirname "$0")/.."

UA="Mozilla/5.0"
adb connect localhost:5555 >/dev/null 2>&1 || true

is_apk () {                 # 0 if $1 looks like an APK (zip magic "PK")
  [ -s "$1" ] || return 1
  [ "$(head -c 2 "$1" 2>/dev/null)" = "PK" ]
}

download_code () {          # $1=name  $2..=codes to try in order
  local name="$1"; shift
  local out="apks/${name}.apk"
  if is_apk "$out"; then echo "  $name: already have it"; return 0; fi
  local code page dest
  for code in "$@"; do
    echo "  $name: resolving code $code ..."
    page=$(curl -fsSL -A "$UA" --max-time 60 "https://aftv.news/${code}" 2>/dev/null) || {
      echo "    (code page fetch failed)"; continue; }
    # The real link is the one non-boilerplate URL on the shortener page
    dest=$(printf '%s' "$page" | grep -oE 'https?://[^"'"'"' <>]+' \
      | grep -viE 'aftvnews|a\.pub\.network|w3\.org|google|gstatic|schema|jquery|bootstrap|cloudflare|fontawesome|twitter|facebook|/cdn-cgi/' \
      | head -1)
    [ -z "$dest" ] && { echo "    (no destination link found)"; continue; }
    echo "    -> $dest"
    curl -fsSL -A "$UA" --max-time 300 -o "$out" "$dest" || true   # follows tinyurl -> host
    if is_apk "$out"; then echo "  $name: downloaded OK ($(du -h "$out" | cut -f1))"; return 0; fi
  done
  echo "  !! $name: could not fetch a valid APK"; rm -f "$out"; return 1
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
