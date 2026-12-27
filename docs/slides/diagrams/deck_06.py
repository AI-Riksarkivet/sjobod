"""The diagrams of deck 6, `06-who-may-do-what.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, Message, Span, bars, sequence, timeline


def _key_set(path: Path) -> None:
    lanes = [
        ("The issuer signs with", [Span(0, 400, "key 1"), Span(400, 690, "key 2", strong=True)]),
        ("Background fetch", [Span(0, 12, ""), Span(300, 312, ""), Span(600, 612, "", bad=True)]),
        ("Fetch for a token", [Span(410, 422, "", strong=True)]),
        ("Keys the catalog holds", [Span(12, 422, "key 1"), Span(422, 690, "keys 1 and 2", strong=True)]),
    ]
    timeline(path, lanes, [(0, "0 s"), (300, "300 s"), (410, "410 s"), (600, "600 s, fails"), (690, "")], lane_height=82)


def _resolve(path: Path) -> None:
    d = Diagram(1600, 590)
    d.group(24, 8, 1010, 574, "Relations OpenFGA works out", "scale")
    d.group(1058, 8, 518, 574, "Tuples it finds", "database")
    d.state(60, 64, 420, "can_write_data", "on table:965c6af7…", strong=True)
    d.state(60, 204, 420, "writer_effective", "on table:965c6af7…")
    d.state(60, 344, 420, "writer_effective", "on namespace:ba2ee7de…")
    d.state(60, 488, 420, "writer", "on namespace:ba2ee7de…")
    d.arrow([(270, 138), (270, 204 - GAP)])
    d.arrow([(270, 278), (270, 344 - GAP)])
    d.arrow([(270, 418), (270, 488 - GAP)])
    d.text(520, 106, "define can_write_data: writer_effective", 21)
    d.text(520, 234, "writer, modifier and owner here: no Erin", 21)
    d.text(520, 266, "so: or writer_effective from parent", 21, weight=600)
    d.text(520, 374, "writer or modifier or owner", 21)
    d.text(520, 406, "or writer_effective from parent", 21)
    d.text(520, 532, "a role's assignees are named", 21)
    d.card(1094, 210, 446, "namespace:ba2ee7de…", "parent of the table", "folder-tree")
    d.card(1094, 330, 446, "role:2d9f248b…#assignee", "writer on the namespace", "users")
    d.card(1094, 466, 446, "user:dex~erin", "assignee of the role", "user", strong=True)
    d.arrow([(915, 258), (1094 - GAP, 258)])
    d.arrow([(845, 525), (1046, 525), (1046, 378), (1094 - GAP, 378)])
    d.arrow([(1317, 426), (1317, 466 - GAP)])
    d.save(path)


def _reads(path: Path) -> None:
    rows = [
        ("yes: reader on the table", 8.0, "8 reads"),
        ("yes: reader on its namespace", 17.0, "17"),
        ("yes: through a role there", 19.0, "19"),
        ("yes: reader on the warehouse", 24.0, "24"),
        ("yes: admin of the project", 35.0, "35"),
        ("no: nothing anywhere", 36.0, "36, every time"),
    ]
    bars(path, rows, strong=5, name_w=360)


def _hidden(path: Path) -> None:
    actors = [
        ("Bob", "user", True), ("Catalog", "door-open", False), ("Postgres", "database", True),
        ("S3 store", "archive", True), ("OpenFGA", "shield-check", True),
    ]  # fmt: skip
    rows = [
        "Name to object",
        Message("Bob", "Catalog", "POST …$stations/describe"),
        Message("Catalog", "S3 store", "__manifest: location of the name"),
        Message("Catalog", "Postgres", "governed_objects: its uuid"),
        "May Bob?",
        Message("Catalog", "OpenFGA", "can_get_metadata on table:aaf53d17…"),
        Message("OpenFGA", "Catalog", "allowed: false", reply=True, bad=True),
        "What may Bob be told?",
        Message("Catalog", "OpenFGA", "can_get_metadata on what is there now: false"),
        Message("Catalog", "OpenFGA", "visible_from_above on warehouse and namespace: false"),
        Message("Catalog", "OpenFGA", "list-objects: does Bob see one through a grant inside? yes", strong=True),
        Message("Catalog", "Bob", "404 table … not found", reply=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _grant(path: Path) -> None:
    actors = [
        ("Alice", "user", True), ("Catalog", "door-open", False), ("OpenFGA", "shield-check", True),
        ("Postgres", "database", True), ("NATS", "radio", True),
    ]  # fmt: skip
    rows = [
        Message("Alice", "Catalog", "POST …/access/grant"),
        Message("Catalog", "OpenFGA", "can_grant_reader, for good?"),
        Message("Catalog", "OpenFGA", "read: stands already?"),
        "Filed, then written",
        Message("Catalog", "Postgres", "INSERT INTO events_owed, state intended"),
        Message("Catalog", "OpenFGA", "write the tuple", strong=True),
        "Announced",
        Message("Catalog", "Postgres", "UPDATE events_owed, state owed"),
        Message("Catalog", "NATS", "publish catalog.control.v1, grant_added"),
        Message("Catalog", "Alice", '200 {"changed": true}', reply=True),
    ]
    sequence(path, actors, rows, row_height=50)


def _two_admins(path: Path) -> None:
    lanes = [
        ("Alice removes Harry", [Span(46, 53, "read"), Span(55.3, 62.5, "write", strong=True), Span(66, 79, "announce, 200")]),
        ("Harry removes Alice", [Span(51, 57, "read"), Span(58.3, 64, "write", bad=True), Span(64.7, 71.5, "read again"), Span(72.5, 77, "409", bad=True)]),
        ("The revision", [Span(46, 60, "revision:2"), Span(60, 82, "revision:3", strong=True)]),
        ("Project's admins", [Span(46, 60, "Alice, Harry"), Span(60, 82, "Alice")]),
    ]
    timeline(path, lanes, [(46, "46 ms"), (55.3, "55 ms"), (64.7, "65 ms"), (82, "82 ms")], lane_height=78)


def _after_a_revoke(path: Path) -> None:
    lanes = [
        ("Reader tuple", [Span(0, 5, "stands"), Span(5, 24, "deleted")]),
        ("Every check", [Span(0, 5, "yes"), Span(5, 24, "no, from the next read", bad=True)]),
        ("New credential", [Span(0, 5, "vended"), Span(5, 24, "403 can_read_data required", bad=True)]),
        ("The one from 4.5 min", [Span(4.5, 19.5, "still opens the table's files, until it expires", strong=True)]),
    ]
    timeline(path, lanes, [(0, "0 min"), (5, "revoke"), (19.5, "19.5 min"), (24, "24")], lane_height=82)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _key_set(out / "06-key-set.svg")
    _resolve(out / "06-resolve.svg")
    _reads(out / "06-reads.svg")
    _hidden(out / "06-hidden.svg")
    _grant(out / "06-grant.svg")
    _two_admins(out / "06-two-admins.svg")
    _after_a_revoke(out / "06-after-a-revoke.svg")
