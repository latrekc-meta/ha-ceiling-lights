"""Brand images served by Home Assistant from the integration's brand folder."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

BRAND = Path(__file__).resolve().parent.parent / "custom_components" / "ceiling_lights" / "brand"

# Home Assistant's brand rules: square icons, landscape logos with the
# shortest side 128-256 px (256-512 px at @2x), PNG with transparency.
EXPECTED = {
    "icon.png": (256, 256),
    "icon@2x.png": (512, 512),
}
LOGOS = {"logo.png": 128, "dark_logo.png": 128, "logo@2x.png": 256, "dark_logo@2x.png": 256}


def _png(path: Path) -> tuple[int, int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    width, height, _depth, colour_type = struct.unpack(">IIBB", data[16:26])
    return width, height, colour_type


@pytest.mark.parametrize(("name", "size"), EXPECTED.items())
def test_icons_are_square_with_alpha(name: str, size: tuple[int, int]) -> None:
    width, height, colour_type = _png(BRAND / name)
    assert (width, height) == size
    assert colour_type == 6  # RGBA


@pytest.mark.parametrize(("name", "height"), LOGOS.items())
def test_logos_are_landscape_with_alpha(name: str, height: int) -> None:
    width, actual, colour_type = _png(BRAND / name)
    assert actual == height
    assert width > height
    assert colour_type == 6


def test_only_known_brand_files() -> None:
    assert {path.name for path in BRAND.iterdir()} == set(EXPECTED) | set(LOGOS)
