#!/usr/bin/env bash
# Convenience runner for the hands-off phases (0 -> 1).
# Stops before APK install, which needs you to upload your APKs first.
set -euo pipefail
cd "$(dirname "$0")"
chmod +x scripts/*.sh

echo "######## Phase 0: reachability ########"
./scripts/00-ip-check.sh
echo
read -r -p "Continue to build? [y/N] " go
[ "$go" = "y" ] || { echo "Stopped."; exit 0; }

echo "######## Phase 1a: base system ########"
./scripts/01-base.sh

echo "######## Phase 1b: Redroid ########"
./scripts/02-redroid.sh

cat <<'EOF'

######## Next steps (manual) ########
1) Upload your APKs into apks/   (see apks/README.md)
2) ./scripts/03-apks.sh          install the apps
3) ./scripts/04-wsscrcpy.sh      the web mirror
4) ./scripts/05-tailscale.sh     the tunnel for iPad / Tesla
5) ./scripts/06-autoupdate.sh    auto-pull future changes from GitHub (run once)
EOF
