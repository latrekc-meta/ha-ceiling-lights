#!/usr/bin/env python3
"""Deploy Ceiling Lights through ha-deploy-kit (backend-only profile)."""

from __future__ import annotations

import sys
from pathlib import Path

from ha_deploy_kit import DeploySettings
from ha_deploy_kit.cli import run

DOMAIN = "ceiling_lights"
LEARN_MORE = "https://github.com/latrekc-meta/ha-ceiling-lights#deploying-from-a-checkout"


def build_settings(root: Path) -> DeploySettings:
    return DeploySettings(domain=DOMAIN, source_root=root, learn_more_url=LEARN_MORE)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parent.parent
    return run(build_settings(root), argv)


if __name__ == "__main__":
    raise SystemExit(main())
