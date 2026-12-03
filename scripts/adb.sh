#!/usr/bin/env bash
# Helper: run any adb command against the Redroid Android.
#   ./scripts/adb.sh devices
#   ./scripts/adb.sh shell
#   ./scripts/adb.sh install something.apk
set -euo pipefail
adb connect localhost:5555 >/dev/null 2>&1 || true
exec adb -s localhost:5555 "$@"
