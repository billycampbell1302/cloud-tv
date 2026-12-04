#!/usr/bin/env bash
# Append a line to the box's event list, shown on the app's Status page.
#   scripts/event.sh "VPN restarted"
cd "$(dirname "$0")/.."
f=player-data/events.log
line="$(date '+%a %d %b %H:%M') $*"
if [ -w "$f" ] || { [ ! -e "$f" ] && [ -w player-data ]; }; then
  echo "$line" >> "$f"
else
  echo "$line" | sudo -n tee -a "$f" >/dev/null 2>&1 || true
fi
# keep it short
if [ "$(wc -l < "$f" 2>/dev/null || echo 0)" -gt 300 ]; then
  tail -n 150 "$f" > "$f.tmp" 2>/dev/null && { mv "$f.tmp" "$f" 2>/dev/null || sudo -n mv "$f.tmp" "$f"; } 2>/dev/null || true
fi
exit 0
