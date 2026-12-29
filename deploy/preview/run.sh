#!/bin/bash
# Preview instance of the card inventory app for the LAN (private data under ~/pcs-private/preview).
# Started by the LaunchDaemon com.pokemoncardscanner.preview (install-preview.sh) or by hand.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${PREVIEW_ENV:-$HOME/pcs-private/preview/preview.env}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE: run scripts/preview_build.py first" >&2; exit 1; }
set -a; . "$ENV_FILE"; set +a
cd "$REPO"
[ -d web/dist ] || { echo "web/dist missing: run (cd web && npm run build)" >&2; exit 1; }
exec "$REPO/.venv/bin/python" -m uvicorn app.main:app --host "${HOST:-0.0.0.0}" --port "${PORT:-8420}" --log-level warning
