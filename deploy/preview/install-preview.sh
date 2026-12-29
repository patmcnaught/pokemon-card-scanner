#!/bin/bash
# One-time install (needs sudo): the preview app starts at boot and restarts if it stops.
# Sol is headless, so a LaunchDaemon (running as patrickplex) is used, like the AI dashboard.
#   sudo deploy/preview/install-preview.sh            install or reinstall
#   sudo deploy/preview/install-preview.sh remove     stop and remove
set -euo pipefail
PLIST=/Library/LaunchDaemons/com.pokemoncardscanner.preview.plist
SRC="$(cd "$(dirname "$0")" && pwd)/com.pokemoncardscanner.preview.plist"
launchctl bootout system/com.pokemoncardscanner.preview 2>/dev/null || true
if [ "${1:-}" = "remove" ]; then rm -f "$PLIST"; echo "removed"; exit 0; fi
install -m 644 -o root -g wheel "$SRC" "$PLIST"
launchctl bootstrap system "$PLIST"
launchctl enable system/com.pokemoncardscanner.preview
sleep 3
launchctl print system/com.pokemoncardscanner.preview | grep -E "state|pid" | head -3
