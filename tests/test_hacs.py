"""HACS installs the zip file attached to each release."""
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_hacs_installs_the_release_zip():
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    manifest = json.loads(
        (ROOT / "custom_components/dreame_wet_dry_vacuum/manifest.json").read_text(encoding="utf-8")
    )
    assert hacs["zip_release"] is True
    # The name given in CLAUDE.md, under Releases.
    assert hacs["filename"] == f"{manifest['domain']}.zip"
    assert hacs["filename"] in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
