"""The product's former name is gone: fail when a file or its path holds it, as a word or in an identifier."""

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from _files_under import files_under
from _judged_text import judged_text, line_hits


ROOT = Path(__file__).resolve().parent.parent

#: The name in its three spellings. A letter before it makes it part of another word, as in Nebraska, unless the name's
#: own capital begins a new part of an identifier.
FORMER_NAME = re.compile(r"(?<![A-Za-z])rask|Rask|(?<![A-Z])RASK")
#: Vendored files, the record of the change, this script, and its test.
EXCLUDED = (
    "/chart/charts/",
    "/lance_docs/",
    "/docs/adr/0241-the-product-is-called-sjobod.md",
    "/scripts/the_former_name_is_gone.py",
    "/tests/unit/test_the_former_name_is_gone.py",
)


def main(argv: Sequence[str] | None = None) -> int:
    """Print every place the former name stands, and answer 1 when there is one."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository to judge")
    args = parser.parse_args(argv)
    hits: list[str] = []
    for name in files_under(args.root, ["."]):
        if any(excluded in f"/{name}" for excluded in EXCLUDED):
            continue
        hits += [f"{name}: the path holds {match.group(0)!r}" for match in FORMER_NAME.finditer(name)]
        path = args.root / name
        text = judged_text(path) if path.is_file() else None
        if text is not None:
            hits += line_hits(name, text, FORMER_NAME)
    for hit in hits:
        print(hit)
    if hits:
        print(f"{len(hits)} place(s) hold the product's former name; people read Sjöbod, machines read sjobod", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
