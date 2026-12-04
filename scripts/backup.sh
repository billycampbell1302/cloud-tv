#!/usr/bin/env bash
# Nightly backup of what can't be re-downloaded: profiles, favourites, watch
# history, resume points, and the box's settings. Keeps the last 14 nights.
#   restore:  sudo tar -xzf ~/cloud-tv-backups/cloudtv-YYYY-MM-DD.tgz -C /
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OWNER="${1:-$(stat -c %U "$REPO")}"
DEST="$(getent passwd "$OWNER" | cut -d: -f6)/cloud-tv-backups"
mkdir -p "$DEST"; chmod 700 "$DEST"
out="$DEST/cloudtv-$(date +%F).tgz"
tar -czf "$out" --exclude="player-data/remux" --exclude="player-data/imgcache" \
    -C / etc/cloud-tv "${REPO#/}/player-data" 2>/dev/null || tar -czf "$out" -C / etc/cloud-tv
chown -R "$OWNER": "$DEST"; chmod 600 "$out"
ls -1t "$DEST"/cloudtv-*.tgz | tail -n +15 | xargs -r rm -f
echo "$(date -Is) backup written: $out ($(du -h "$out" | cut -f1))"
