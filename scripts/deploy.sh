#!/usr/bin/env sh
# Thin wrapper around scripts/deploy.py. The real default DEPLOYS (not
# read-only); pass --check or --dry-run to preview.
#
# Always runs deploy.py with the repository's own .venv, never the system
# python3. On first run it creates .venv and installs requirements-dev.txt
# (which pins ha-deploy-kit), then reuses it; it reinstalls whenever that file
# changes, so a bumped pin or an interrupted install is fixed on the next run.
#
# Shared by every project: copy it verbatim from ha-deploy-kit
# (src/ha_deploy_kit/metadata/deploy.sh) to scripts/deploy.sh; do not edit it.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
VENV="$ROOT/.venv"
REQUIREMENTS="$ROOT/requirements-dev.txt"
INSTALLED="$VENV/.requirements-dev.txt"

if [ ! -f "$REQUIREMENTS" ]; then
    echo "deploy: $REQUIREMENTS not found; create it with the pinned deploy dependency (ha-deploy-kit==<version>)" >&2
    exit 2
fi
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
if ! cmp -s "$REQUIREMENTS" "$INSTALLED"; then
    "$VENV/bin/python" -m pip install -q --disable-pip-version-check -r "$REQUIREMENTS"
    cp "$REQUIREMENTS" "$INSTALLED"
fi

exec "$VENV/bin/python" "$DIR/deploy.py" "$@"
