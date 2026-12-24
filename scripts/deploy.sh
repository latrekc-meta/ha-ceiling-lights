#!/usr/bin/env sh
# Deploy changed files. The default DEPLOYS; pass --check or --dry-run to preview.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
VENV="$ROOT/.venv"

if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install -q -r "$ROOT/requirements-dev.txt"
fi

exec "$VENV/bin/python" "$DIR/deploy.py" "$@"
