"""HACS installs the zip file attached to each release."""
import json
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def test_hacs_installs_the_release_zip():
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    manifest = json.loads(
        (ROOT / "custom_components/dreame_wet_dry_vacuum/manifest.json").read_text(encoding="utf-8")
    )
    assert hacs["zip_release"] is True
    # The name of the file attached to every release.
    assert hacs["filename"] == f"{manifest['domain']}.zip"


def _png_header(path):
    """Return the width, height and color type of a PNG file."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24]) + (data[25],)


@pytest.mark.parametrize(("name", "size"), [("icon.png", 256), ("icon@2x.png", 512)])
def test_icon_has_the_size_home_assistant_expects(name, size):
    icon = ROOT / "custom_components/dreame_wet_dry_vacuum/brand" / name
    # Color type 6: with transparency, for the light and dark themes.
    assert _png_header(icon) == (size, size, 6)


def test_readme_banner_exists():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "/main/images/banner.png" in readme
    # The size GitHub expects for the preview of a shared link.
    assert _png_header(ROOT / "images/banner.png")[:2] == (1280, 640)
