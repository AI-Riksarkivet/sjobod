"""The diagrams of deck 4, `04-the-catalog-one-door-to-every-table.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, Message, Span, bars, sequence, timeline


def _describe(path: Path) -> None:
    actors = [
        ("Client", "workflow", True), ("Catalog", "door-open", False), ("Postgres", "database", True),
        ("S3 store", "archive", True), ("OpenFGA", "shield-check", True),
    ]  # fmt: skip
    rows = [
        "Whose name is it?",
        Message("Client", "Catalog", "POST …/describe"),
        Message("Catalog", "Postgres", "warehouse research?"),
        Message("Catalog", "S3 store", "__manifest: research$bronze$recordings"),
        Message("Catalog", "Postgres", "claimed_path = …/77d3…"),
        "May Alice, and how much?",
        Message("Catalog", "OpenFGA", "table:77d3…: can_get_metadata? can_write_data?", strong=True),
        "What does a credential for it have to cover?",
        Message("Catalog", "Postgres", "the row again, its bases"),
        Message("Catalog", "S3 store", "list _versions/, _refs/branches/"),
        Message("Catalog", "S3 store", "AssumeRoleWithWebIdentity"),
        Message("Catalog", "Client", "200, with a credential", reply=True),
    ]
    sequence(path, actors, rows, row_height=43)


def _rename(path: Path) -> None:
    d = Diagram(1600, 430)
    d.group(330, 6, 940, 186, "the row says owed_step = 'rename'; the table answers 409 to other changes")
    d.state(24, 82, 250, "revision 1", "nothing owed")
    d.state(364, 82, 250, "old name there", "revision 2")
    d.state(674, 82, 250, "no name there", "between two commits")
    d.state(984, 82, 250, "new name there", "name not yet on the row")
    d.state(1326, 82, 250, "revision 3", "nothing owed", strong=True, end=True)
    for left, right in ((274, 364), (614, 674), (924, 984), (1234, 1326)):
        d.arrow([(left, 119), (right - 6, 119)])
    d.card(24, 316, 420, "Withdrawn", "the old name stays", "ban")
    d.card(590, 316, 420, "Registered again", "under the new name", "refresh-cw")
    d.card(1156, 316, 420, "Finished", "the new name on the row", "circle-check")
    d.arrow([(489, 156), (489, 250), (234, 250), (234, 316 - GAP)], dashed=True)
    d.arrow([(799, 156), (799, 316 - GAP)], dashed=True)
    d.arrow([(1109, 156), (1109, 250), (1366, 250), (1366, 316 - GAP)], dashed=True)
    d.arrow([(1010, 364), (1156 - GAP, 364)], dashed=True)
    d.pill((799, 250), "the request stopped here: 15 minutes later")
    d.save(path)


def _append(path: Path) -> None:
    actors = [("pylance", "file-code", True), ("Catalog", "door-open", False), ("S3 store", "archive", True)]
    rows = [
        Message("pylance", "Catalog", "describe"),
        Message("Catalog", "pylance", '"managed_versioning": true, and a credential', reply=True),
        Message("pylance", "Catalog", "version/list?limit=1&descending=true"),
        "With Alice's credential",
        Message("pylance", "S3 store", "GET _versions/…614.manifest"),
        Message("pylance", "S3 store", "PUT data/1010….lance, _transactions/1-cb66….txn"),
        Message("pylance", "S3 store", "PUT _versions/…613.manifest-33b39303-…"),
        "With the catalog's own",
        Message("pylance", "Catalog", "version/create, version 2"),
        Message("Catalog", "S3 store", "two copies of the manifest; judge one"),
        Message("Catalog", "S3 store", "…613.manifest, If-None-Match: *", strong=True),
        Message("Catalog", "pylance", '200 {"version": 2}', reply=True),
    ]
    sequence(path, actors, rows, row_height=42)


def _copies(path: Path) -> None:
    lanes = [
        ("…613.manifest-33b3…", [Span(0, 1192, "staged by the client, who can write over it")]),
        ("d11674….manifest", [Span(186, 741, "judged")]),
        ("d12670….manifest", [Span(238, 1139, "kept to become version 2")]),
        ("…613.manifest", [Span(1093, 1303, "version 2", strong=True)]),
    ]
    timeline(path, lanes, [(0, "staged"), (325, "325 ms"), (650, "650 ms"), (975, "975 ms"), (1303, "answered")], lane_height=66)


def _race(path: Path) -> None:
    actors = [("Alice's first job", "workflow", True), ("Catalog", "door-open", False), ("Alice's second job", "workflow", True)]
    rows = [
        "Both read version 3, and both staged a version 4",
        Message("Alice's first job", "Catalog", "version/create, version 4"),
        Message("Alice's second job", "Catalog", "version/create, version 4"),
        Message("Catalog", "Alice's second job", "409, code 14", reply=True, bad=True),
        Message("Catalog", "Alice's first job", "200, version 4", reply=True, strong=True),
        "The second finds out what happened",
        Message("Alice's second job", "Catalog", "version/describe, version 4"),
        Message("Alice's second job", "Alice's second job", "GET that manifest: is it mine? No", "the same rows, staged again as version 5"),
        Message("Alice's second job", "Catalog", "version/create, version 5"),
        Message("Catalog", "Alice's second job", "200, version 5", reply=True, strong=True),
    ]
    sequence(path, actors, rows, row_height=43)


def _lifetimes(path: Path) -> None:
    lanes = [
        ("pod's token, 10 min", [Span(at, at + 8, str(at // 8 + 1)) for at in range(0, 40, 8)]),
        ("the catalog's session", [Span(0, 30, "60 min, exchanged at half of it"), Span(30, 45, "the next one")]),
        ("Alice's job", [Span(0, 14, "credential 1"), Span(14, 28, "2"), Span(28, 42, "3")]),
        ("Bob, revoked at 5", [Span(0, 5, "allowed"), Span(5, 15, "still opens the store", bad=True)]),
    ]
    timeline(path, lanes, [(0, "0"), (5, "5 min"), (15, "15 min"), (30, "30 min"), (45, "45 min")], lane_height=68)


def _memory(path: Path) -> None:
    rows = [("a catalog, resting", 279.0, "279 MiB"), ("one insert of 128 MiB", 792.0, "792 MiB"), ("eight at once", 3789.0, "3.7 GiB")]
    bars(path, rows, width=1500, name_w=330)


def draw(out: Path) -> None:
    """Write the diagrams of the deck into `out`."""
    _describe(out / "04-describe.svg")
    _rename(out / "04-rename.svg")
    _append(out / "04-append.svg")
    _copies(out / "04-copies.svg")
    _race(out / "04-race.svg")
    _lifetimes(out / "04-lifetimes.svg")
    _memory(out / "04-memory.svg")
