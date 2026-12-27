"""Fail when a file holds a name this repository refuses.

Usage:
    uv run python scripts/refused_names.py
    uv run python scripts/refused_names.py --root <tree>   # a tree with no `.git` too
"""

import argparse
import codecs
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from _files_under import files_under
from _judged_text import judged_text, line_hits, spelled
from pydantic import BaseModel, ConfigDict


ROOT: Final = Path(__file__).resolve().parent.parent

#: Upstream's files, which no rule judges: Lance's docs at the root, and the sub-charts of any chart.
VENDORED: Final = re.compile(r"^lance_docs/|(^|/)chart/charts/")
#: The top-level directories and files that are code. A rule about code leaves `docs/` out: a comparison and a decision's
#: history belong there.
CODE: Final = frozenset(
    {"packages", "services", "operator", "tests", "chart", "deploy", "scripts", "frontend", ".dagger", ".docker", ".github"}
    | {"conftest.py", "Makefile", "pyproject.toml", "prek.toml", ".importlinter", ".vulture-whitelist.py"}
)
#: This script and its test spell the names they refuse.
ITSELF: Final = frozenset({"scripts/refused_names.py", "tests/unit/test_the_repository_holds_no_refused_name.py"})

_INSTITUTION: Final = spelled("riksarkivet")
#: What follows the institution's name in an address: a path, the Pages host, or `<repo>-<sha>` as bun's lockfile writes it.
_ADDRESS_TAIL: Final = r"/|\.github\.io|-[a-z0-9_.-]+-[0-9a-f]{7}\b"
#: In rot13, so that a search for the name in this repository finds nothing.
_FORMER_NAME: Final = codecs.decode("enfx", "rot13")


class RefusedName(BaseModel):
    """One rule: the name it refuses, the files it judges and what a hit is told."""

    model_config = ConfigDict(frozen=True)

    found: re.Pattern[str]
    says: str
    #: The top-level entries judged. None judges every file.
    within: frozenset[str] | None = None
    #: The files that may hold the name.
    spared: frozenset[str] = frozenset()
    paths_too: bool = False

    def hits(self, name: str, text: str) -> list[str]:
        """Each place the file `name`, holding `text`, breaks the rule."""
        if name in self.spared or (self.within is not None and name.split("/", 1)[0] not in self.within):
            return []
        in_path = [f"{name}: the path holds {match.group(0)!r}" for match in self.found.finditer(name)] if self.paths_too else []
        return in_path + line_hits(name, text, self.found)


RULES: Final = (
    RefusedName(
        found=re.compile("|".join(map(spelled, ("gravitino", "lakekeeper", "polaris"))), re.IGNORECASE),
        within=CODE,
        spared=ITSELF | {"packages/lakehouse/src/lakehouse/events/openlineage_models.py"},  # generated from upstream's schemas
        says="where code names a reference product; write the rationale itself and keep the comparison in docs/ or an ADR",
    ),
    RefusedName(
        # The image registry is an address whatever follows the name; any other needs `ai-` before it and a tail after it.
        found=re.compile(rf"(?<!ghcr\.io/ai-)(?:(?<!ai-){_INSTITUTION}|{_INSTITUTION}(?!{_ADDRESS_TAIL}))", re.IGNORECASE),
        spared=ITSELF,
        says="where a file names an institution outside an address; describe Sjöbod by what it is",
    ),
    RefusedName(
        # A letter before the name makes it part of another word, as in Nebraska, unless the name's own capital begins a
        # new part of an identifier.
        found=re.compile(rf"(?<![A-Za-z]){_FORMER_NAME}|{_FORMER_NAME.capitalize()}|(?<![A-Z]){_FORMER_NAME.upper()}"),
        paths_too=True,
        says="hold the product's former name; people read Sjöbod, machines read sjobod",
    ),
    RefusedName(
        found=re.compile(spelled("dapr"), re.IGNORECASE),
        within=CODE,
        spared=ITSELF | {"pyproject.toml", ".importlinter"},  # they refuse its import
        says="where code names Dapr: the lakehouse runs none (ADR 0207; the sjobod-architecture skill names where each need is met)",
    ),
)


def main(argv: Sequence[str] | None = None) -> int:
    """Print every place a rule refuses, and answer 1 when there is one."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository to judge")
    root: Path = parser.parse_args(argv).root

    hits: list[list[str]] = [[] for _ in RULES]
    for name in files_under(root, ["."]):
        if VENDORED.search(name):
            continue
        path = root / name
        text = (judged_text(path) if path.is_file() else None) or ""
        for rule, found in zip(RULES, hits, strict=True):
            found += rule.hits(name, text)

    broken = [(rule, found) for rule, found in zip(RULES, hits, strict=True) if found]
    for _, found in broken:
        print("\n".join(found))
    for rule, found in broken:
        print(f"{len(found)} place(s) {rule.says}", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
