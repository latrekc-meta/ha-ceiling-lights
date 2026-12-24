"""Packaging checks that need no Home Assistant runtime."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "ceiling_lights"


def test_manifest_pins_requirements_exactly() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text())

    assert manifest["domain"] == "ceiling_lights"
    assert manifest["config_flow"] is True
    assert manifest["single_config_entry"] is True
    assert all("==" in req and "+" not in req for req in manifest["requirements"])
    dev = (ROOT / "requirements-dev.txt").read_text()
    for requirement in manifest["requirements"]:
        assert requirement in dev


def test_wheel_integration_is_optional_at_load() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text())

    assert "ikea_bilresa" in manifest["after_dependencies"]
    assert "ikea_bilresa" not in manifest["dependencies"]


def test_minimum_home_assistant() -> None:
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert hacs["homeassistant"] == "2026.10.0"


def test_translations_match_strings() -> None:
    strings = json.loads((COMPONENT / "strings.json").read_text())
    english = json.loads((COMPONENT / "translations" / "en.json").read_text())

    assert english == strings


def test_changelog_has_the_manifest_version() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    changelog = (ROOT / "CHANGELOG.md").read_text()

    assert re.search(rf"^## \[?{re.escape(manifest['version'])}\]?", changelog, re.MULTILINE)


def test_no_personal_entity_ids_in_tracked_sources() -> None:
    """Room profiles are configured in the UI; nothing names a real room."""
    for path in [*COMPONENT.rglob("*.py"), *COMPONENT.rglob("*.json"), ROOT / "README.md"]:
        text = path.read_text()
        assert "mark_room" not in text, path
        assert "living_room_ceiling_light" not in text, path
