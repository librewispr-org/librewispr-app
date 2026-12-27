"""The text of a release page: what docs/release-notes.md says about this version, with the files that are really there.

    python packaging/notes.py TAG FOLDER > notes.md

Asked by the workflow. So the names of the files, which have the version in them, can't get old, and what earlier versions brought isn't on the page."""
from __future__ import annotations

import re
import sys
from pathlib import Path

NOTES = Path(__file__).parents[1] / "docs/release-notes.md"
PAGES = "https://github.com/librewispr-org/librewispr-app/releases"
HERE = f"**[All files of the newest version]({PAGES}/latest)**\n"  # what stands there in the documentation, where nobody knows the files
FILES = {"Windows 10 or 11": "LibreWispr-{}-setup.exe", "Mac with Apple silicon, macOS 14 or later": "LibreWispr-{}-apple-silicon.dmg", "Mac with an Intel processor, macOS 14 or later": "LibreWispr-{}-intel.dmg",
         "Ubuntu, Debian, Linux Mint, Pop!_OS": "librewispr_{}_amd64.deb", "Other GNU/Linux systems": "LibreWispr-{}-x86_64.AppImage"}


def page(tag: str, there: set[str]) -> str:
    version, notes = tag.removeprefix("v"), NOTES.read_text(encoding="utf-8")
    title, text = re.match(r"# (\S+)\n+(.*?)(?=^# |\Z)", notes, re.M | re.S).groups()
    if title not in (version, version.removesuffix(".0")):
        raise SystemExit(f"docs/release-notes.md begins with {title}, and this is {version}")
    if text.count(HERE) != 1:
        raise SystemExit("docs/release-notes.md has no place for the files")
    names = {what: name.format(version) for what, name in FILES.items()}
    if missing := set(names.values()) - there:
        raise SystemExit(f"Not in this release: {', '.join(sorted(missing))}")
    rows = "".join(f"| {what} | [{name}]({PAGES}/download/{tag}/{name}) |\n" for what, name in names.items())
    return text.replace(HERE, f"| Your computer | File |\n| --- | --- |\n{rows}").rstrip() + f"\n\n[What earlier versions brought]({PAGES.removesuffix('/releases')}/blob/main/docs/release-notes.md)\n"


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    print(page(sys.argv[1], {f.name for f in Path(sys.argv[2]).iterdir()}), end="")
