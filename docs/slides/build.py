"""Prepare the decks for Marp: draw the diagrams, put the theme's fonts and mark into it, and lay each deck out beside its files.

`dagger call slides` runs this, then renders each deck. Python's standard library is all it needs.
"""

import argparse
import base64
import importlib
import re
import shutil
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE / "diagrams"))

from svgkit import MAGENTA, MUTED, icon  # noqa: E402 — the kit lies in the directory the line above adds


DECK = re.compile(r"\d\d-[a-z0-9-]+\.md")
MEDIA = {".woff2": "font/woff2", ".svg": "image/svg+xml"}


def inlined(css: Path) -> str:
    """The stylesheet with each relative url() replaced by the file's bytes."""

    def data(match: re.Match[str]) -> str:
        file = css.parent / match.group(1)
        return f'url("data:{MEDIA[file.suffix]};base64,{base64.b64encode(file.read_bytes()).decode()}")'

    return re.sub(r'url\("([^":]+)"\)', data, css.read_text())


def place(reference: str, assets: Path) -> bool:
    """Put the file a deck names as `assets/<reference>` there, unless a diagram already is. False when nothing has that name."""
    target = assets / reference
    if target.exists():
        return True
    if icon_name := re.fullmatch(r"icon-(.+?)(-muted)?\.svg", reference):
        if not (HERE / "diagrams" / "icons" / f"{icon_name[1]}.svg").exists():
            return False
        target.write_text(icon(icon_name[1], MUTED if icon_name[2] else MAGENTA))
        return True
    picture = ROOT / "docs" / "assets" / "console" / reference
    if not picture.exists():
        return False
    shutil.copy(picture, target)
    return True


def missing_sources(text: str) -> list[str]:
    """The repository paths on the deck's `Sources:` lines that do not exist."""
    named = [path for line in re.findall(r"^Sources: (.+?)$", text, re.MULTILINE) for path in re.findall(r"`([^`]+)`", line)]
    return [path for path in named if not (ROOT / path).exists()]


def main() -> int:
    """Write everything Marp needs to the directory named, and answer 1 when a deck names a file that is not there."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="an empty or new directory")
    parser.add_argument("--only", metavar="NN", default="", help="the number of the one deck to prepare")
    arguments = parser.parse_args()
    out, only = Path(arguments.out), str(arguments.only)
    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (out / "sjobod.css").write_text(inlined(HERE / "theme" / "sjobod.css"))
    for module in sorted((HERE / "diagrams").glob(f"deck_{only}*.py")):
        importlib.import_module(module.stem).draw(assets)

    problems: list[str] = []
    for deck in sorted(path for path in HERE.glob(f"{only}*.md") if DECK.fullmatch(path.name)):
        text = deck.read_text()
        problems += [f"{deck.name}: no assets/{name}" for name in sorted(set(re.findall(r"assets/([\w.-]+)", text))) if not place(name, assets)]
        problems += [f"{deck.name}: no source {path}" for path in missing_sources(text)]
        shutil.copy(deck, out / deck.name)
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
