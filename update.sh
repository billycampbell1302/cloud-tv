#!/usr/bin/env bash
# Pull the latest changes from GitHub right now (don't wait for the 15-min timer).
#   ./update.sh
exec "$(dirname "$0")/scripts/self-update.sh"
