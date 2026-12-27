"""The diagrams of deck 2, `02-bring-your-own-pipeline.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, MUTED, RED, TINT, Diagram, Message, Span, bars, sequence, timeline


def _one_pass(path: Path) -> None:
    actors = [("Pipeline", "workflow", True), ("Catalog", "door-open", False), ("S3 store", "archive", True)]
    rows = [
        "Find work",
        Message("Pipeline", "Catalog", "GET …/commit-events?since=3&table=…recordings"),
        Message("Catalog", "Pipeline", "recordings has a version 2; cursor 5", reply=True),
        "Read that version",
        Message("Pipeline", "Catalog", "POST …/describe, then …/version/describe"),
        Message("Catalog", "Pipeline", "location, a vended read key, the manifest's path", reply=True),
        Message("Pipeline", "S3 store", "GET the manifest and data/….lance, with the vended key"),
        "Write, naming the run, then save the place",
        Message("Pipeline", "Catalog", "POST …segments/merge_insert: rows, run, input, key", strong=True),
        Message("Catalog", "S3 store", "data file, then the manifest of version 3"),
        Message("Catalog", "Pipeline", '200 {"version": 3}', reply=True),
        Message("Pipeline", "Pipeline", "cursor file: 5"),
    ]
    sequence(path, actors, rows, row_height=48)


def _crash(path: Path) -> None:
    d = Diagram(1600, 430)
    steps = (
        ("ask the feed", "GET commit-events"),
        ("read version 2", "from the store"),
        ("write segments", "merge_insert"),
        ("save the cursor", "rename a file"),
    )
    crashes = (("A", 390), ("B", 780), ("C", 1170), ("D", 1530))
    for index, (name, sub) in enumerate(steps):
        d.state(40 + index * 390, 24, 290, name, sub, strong=index == 2, end=index == 3)
        if index:
            d.arrow([(40 + index * 390 - 100, 61), (40 + index * 390 - GAP, 61)])
    d.arrow([(1500, 61), (1576, 61)])
    found = (
        ("nothing was done", "the pass starts over"),
        ("only reads were done", "the same rows are read again"),
        ("version 3 is in", "same event, same key: the first answer comes back"),
        ("all is done", "the next pass asks from here"),
    )
    for (name, x), (state, then) in zip(crashes, found, strict=True):
        color = RED if name in "BC" else MUTED
        mark = x if name != "D" else 1538
        d.front.append(f'<line x1="{mark}" y1="46" x2="{mark}" y2="176" stroke="{color}" stroke-width="3" stroke-dasharray="6 5"/>')
        d.front.append(f'<circle cx="{mark}" cy="192" r="21" fill="{color}"/>')
        d.text(mark, 200, name, 22, weight=700, color="#ffffff", middle=True)
        left = 40 + 390 * "ABCD".index(name)
        d.back.append(
            f'<rect x="{left}" y="240" width="350" height="170" rx="14" fill="{TINT if name in "BC" else "#ffffff"}" stroke="{HAIR}" stroke-width="2"/>'
        )
        d.text(left + 20, 276, f"Killed at {name}", 20, weight=600, color=color)
        d.text(left + 20, 310, state, 22, weight=600)
        words, line, y = then.split(), "", 344
        for word in words:
            if len(f"{line} {word}") > 29:
                d.text(left + 20, y, line, 20, color=INK)
                line, y = word, y + 28
            else:
                line = f"{line} {word}".strip()
        d.text(left + 20, y, line, 20, color=INK)
    d.save(path)


def _ten_million(path: Path) -> None:
    rows = [("Through the door: one insert", 240_000_480, "240 MB"), ("Directly: 4 workers, 1 commit", 7_476, "7.5 KB")]
    bars(path, rows, strong=1, name_w=330)


def _workers(path: Path) -> None:
    lanes = [
        ("Through the door", [Span(0, 10.1, "one insert request: 10.1 s")]),
        ("Files first", [Span(0, 1.71, "4 workers", strong=True), Span(1.75, 2.53, "commit", strong=True)]),
    ]
    timeline(path, lanes, [(0, "0 s"), (2.53, "2.5 s"), (4, "4"), (6, "6"), (8, "8"), (10.4, "10.4 s")], lane_height=74)


def _clocks(path: Path) -> None:
    lanes = [
        ("The job", [Span(0, 100, "writes files"), Span(104, None, "commits", below=True)]),
        ("Token in the file", [Span(0, 47.5, "token 1", strong=True), Span(48, 95.5, "token 2", strong=True), Span(96, 120, "token 3", strong=True)]),
        ("Vended keys", [Span(14 * n, min(14 * n + 13.4, 120), f"key {n + 1}") for n in range(9)]),
        ("A key copied by hand", [Span(0, 15, "works"), Span(15.4, 120, "refused by the store", bad=True)]),
    ]
    timeline(path, lanes, [(0, "0 min"), (15, "15"), (30, "30"), (60, "60"), (90, "90"), (120, "120 min")], lane_height=74)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _one_pass(out / "02-one-pass.svg")
    _crash(out / "02-crash.svg")
    _ten_million(out / "02-ten-million.svg")
    _workers(out / "02-workers.svg")
    _clocks(out / "02-clocks.svg")
