"""Prepare the decks for Marp: draw the diagrams, put the theme's fonts and mark into it, and lay each deck out beside its files.

`dagger call slides` runs this, then renders each deck. It needs Python 3.15 and nothing beside it.
"""

import argparse
import base64
import html
import importlib
import re
import shutil
import statistics
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE / "diagrams"))

from svgkit import FAULTS, MAGENTA, MUTED, icon  # noqa: E402 — the kit lies in the directory the line above adds


DECK = re.compile(r"\d\d-[a-z0-9-]+\.md")
MEDIA = {".woff2": "font/woff2", ".svg": "image/svg+xml"}
#: What one slide may hold. A slide is read in the seconds before the audience listens again; what is longer belongs in its notes.
WORDS, TITLE_WORDS, CODE_LINES, TABLE_ROWS = 60, 14, 10, 6
#: The part of a deck's slides, its cover and its end left out, that show a picture.
PICTURED = 0.8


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


def drawn_words(slide: str, assets: Path) -> str:
    """The text inside the drawings a slide shows."""
    drawings = [assets / name for name in re.findall(r"assets/([\w.-]+\.svg)", slide)]
    return " ".join(text[1] for drawing in drawings if drawing.exists() for text in re.finditer(r"<text[^>]*>([^<]*)", drawing.read_text()))


def content(text: str) -> list[tuple[int, str]]:
    """The slides of a deck with their numbers, its cover and its end left out."""
    return [(number, slide) for number, slide in enumerate(re.split(r"\n---\n", text)[1:], 1) if "_class: lead" not in slide]


def words(slide: str, assets: Path) -> int:
    """How many words the audience sees on a slide, those in its picture included."""
    shown = re.sub(r"<!--.*?-->", "", slide, flags=re.DOTALL)
    text = html.unescape(re.sub(r"!\[.*?\]\(.*?\)|<[^>]+>|```\w*", " ", shown)) + " " + html.unescape(drawn_words(shown, assets))
    return len(re.findall(r"\w[\w'.$~:/-]*", text))


def too_much(slide: str, assets: Path) -> list[str]:
    """What a slide holds beyond its limits, and the notes it lacks."""
    shown = re.sub(r"<!--.*?-->", "", slide, flags=re.DOTALL)
    code = "\n".join(re.findall(r"```\w*\n(.*?)```|<pre><code>(.*?)</code>", shown, re.DOTALL)[0]) if re.search(r"```|<pre>", shown) else ""
    title = re.search(r"^# (.+)$", shown, re.MULTILINE)
    counts = [
        ("words", words(slide, assets), WORDS),
        ("words in its title", len(title[1].split()) if title else 0, TITLE_WORDS),
        ("lines of code", len(code.strip().splitlines()), CODE_LINES),
        ("table rows", shown.count("<tr>") + len(re.findall(r"^\|", shown, re.MULTILINE)), TABLE_ROWS),
    ]
    found = [f"{count} {what}, and {limit} is the most" for what, count, limit in counts if count > limit]
    return found if re.search(r"^Sources: ", slide, re.MULTILINE) else [*found, "no note with a line of `Sources: `"]


def over_budget(text: str, assets: Path) -> list[str]:
    """The slides of a deck that hold too much, and whether enough of them show a picture."""
    slides = content(text)
    found = [f"slide {number}: {problem}" for number, slide in slides for problem in too_much(slide, assets)]
    pictured = sum("assets/" in slide for _, slide in slides)
    if pictured < PICTURED * len(slides):
        found.append(f"{pictured} of {len(slides)} slides show a picture, and {PICTURED:.0%} should")
    return found


def measured(text: str, assets: Path) -> str:
    """How full a deck's slides are, in one line."""
    slides = [slide for _, slide in content(text)]
    counts = [words(slide, assets) for slide in slides]
    pictured = sum("assets/" in slide for slide in slides)
    return f"{len(slides) + 2} slides, {statistics.median(counts):g} words on the middle one and {max(counts)} on the fullest, {pictured} with a picture"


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

    problems = list(FAULTS)
    for deck in sorted(path for path in HERE.glob(f"{only}*.md") if DECK.fullmatch(path.name)):
        text = deck.read_text()
        problems += [f"{deck.name}: no assets/{name}" for name in sorted(set(re.findall(r"assets/([\w.-]+)", text))) if not place(name, assets)]
        problems += [f"{deck.name}: no source {path}" for path in missing_sources(text)]
        problems += [f"{deck.name}: {problem}" for problem in over_budget(text, assets)]
        shutil.copy(deck, out / deck.name)
        print(f"{deck.name}: {measured(text, assets)}")
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
