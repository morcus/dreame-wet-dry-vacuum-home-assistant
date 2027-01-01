"""Print the version of Home Assistant to test: minimum, stable or beta.

Give it to pip as an exact version: otherwise pip silently installs an old one
when the newest needs a more recent Python.
"""
import json
import sys
import urllib.request
from pathlib import Path

from pip._vendor.packaging.version import Version


def main(wanted: str) -> str:
    if wanted == "minimum":
        hacs = Path(__file__).parent.parent / "hacs.json"
        return json.loads(hacs.read_text(encoding="utf-8"))["homeassistant"]
    with urllib.request.urlopen("https://pypi.org/pypi/homeassistant/json", timeout=30) as reply:
        releases = json.load(reply)["releases"]
    versions = [
        Version(name)
        for name, files in releases.items()
        if files and not all(file["yanked"] for file in files)
    ]
    if wanted == "stable":
        versions = [version for version in versions if not version.is_prerelease]
    return str(max(versions))


if __name__ == "__main__":
    print(main(sys.argv[1]))
