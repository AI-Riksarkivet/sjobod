"""The diagrams of deck 12, `12-when-things-break.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, Message, Span, bars, sequence, timeline


def _openfga_away(path: Path) -> None:
    lanes = [
        ("OpenFGA", [Span(0, 17.2, "stopped", bad=True), Span(17.2, 24, "answers", strong=True)]),
        ("Requests", [Span(0, 1.81, "3 tries"), Span(1.81, 3.21, "3 tries"), Span(3.21, 4.72, ""), Span(5.0, None, "8 in 0.4 s"), Span(19.9, None, "200")]),
        ("The circuit", [Span(0, 4.76, "closed"), Span(4.76, 19.8, "open for 15 s: nothing is sent", bad=True), Span(19.8, 24, "closed")]),
        ("GET /readyz", [Span(0, 3.85, "200"), Span(3.85, 18.9, "503 unhealthy", bad=True), Span(18.9, 24, "200")]),
    ]
    timeline(path, lanes, [(0, "0 s"), (5, "5"), (10, "10"), (15, "15"), (20, "20"), (24, "24 s")], lane_height=78)


def _circuit(path: Path) -> None:
    d = Diagram(1600, 250)
    d.state(40, 90, 340, "closed", "counts outages in a row")
    d.state(640, 90, 340, "open", "503, nothing is sent", bad=True)
    d.state(1220, 90, 340, "15 s have passed", "calls are sent again", strong=True)
    d.arrow([(380, 127), (640 - GAP, 127)], "the 5th outage")
    d.arrow([(980, 127), (1220 - GAP, 127)], "time")
    d.arrow([(1390, 90), (1390, 34), (210, 34), (210, 90 - GAP)], "the first call to end was answered")
    d.arrow([(1390, 164), (1390, 220), (810, 220), (810, 164 + GAP)], "or it was an outage")
    d.save(path)


def _late_write(path: Path) -> None:
    actors = [("Client", "workflow", True), ("Catalog", "door-open", False), ("S3 store", "archive", True), ("Postgres", "database", True)]
    rows = [
        Message("Client", "Catalog", "POST …/insert, 1 row"),
        Message("Catalog", "S3 store", "the manifest of version 2", strong=True),
        Message("Catalog", "Postgres", "INSERT INTO sjobod.provenance …: waits for a lock"),
        "3 s after the start: the deadline",
        Message("Catalog", "Client", "503, its outcome is unknown", reply=True, bad=True),
        Message("Postgres", "Catalog", "the lock is free, the row could be written", reply=True),
        Message("Catalog", "Postgres", "ROLLBACK: LateCommitRefusedError", bad=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _noticed(path: Path) -> None:
    rows = [
        ("object store refuses connections", 6.3, "6.3 s, then 503"),
        ("object store accepts and never answers", 6.6, "6.6 s, then 503"),
        ("OpenFGA refuses connections", 3.9, "3.9 s, then 503"),
        ("OpenFGA accepts and never answers", 5.4, "5.4 s, then 503"),
        ("Postgres refuses connections", 3.9, "3.9 s, then 200 degraded"),
        ("Postgres accepts and never answers", 8.1, "8.1 s, then 200 degraded"),
    ]
    bars(path, rows, width=1600, name_w=470)


def _drain(path: Path) -> None:
    lanes = [
        ("An append", [Span(0, 5.08, "uploads until 4.8 s, commits, answers 200", strong=True)]),
        ("/readyz", [Span(0, 1.54, "200"), Span(1.54, 5.18, "503 shutting_down", bad=True)]),
        ("/livez", [Span(0, 5.14, "200")]),
        ("New connections", [Span(0, 1.62, "accepted"), Span(1.62, 5.3, "refused", bad=True)]),
        ("The process", [Span(1.5, None, "SIGTERM"), Span(5.3, None, "ends")]),
    ]
    timeline(path, lanes, [(0, "0 s"), (1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "5"), (6, "6 s")], lane_height=68)


def _signing(path: Path) -> None:
    lanes = [
        ("Secret store", [Span(0, 1.8, "", bad=True), Span(1.8, 16.8, "answers", strong=True), Span(16.8, 26, "sealed", bad=True)]),
        ("Signing key", [Span(1.5, 16.5, "none: asks again every 15 s"), Span(16.5, 26, "held", strong=True)]),
        ("A create", [Span(1.74, None, "503, Retry-After: 15", bad=True), Span(16.7, None, "200"), Span(24.8, None, "200")]),
        ("GET /readyz", [Span(1.5, 16.6, "503 unhealthy", bad=True), Span(16.6, 21.6, "200 ready"), Span(21.6, 26, "200 degraded")]),
    ]
    timeline(path, lanes, [(0, "0 s"), (5, "5"), (10, "10"), (15, "15"), (20, "20"), (26, "26 s")], lane_height=74)


def _kill(path: Path) -> None:
    d = Diagram(1600, 250)
    d.row(
        24,
        [
            ("4 writers", "one table,\n10 commits landed", "users"),
            ("2 in flight", "somebody is always\nin the middle", "workflow"),
            ("SIGKILL", "every catalog pod,\nno time to finish", "circle-x"),
            ("An answer lost?", "if none was, kill\nagain, 3 times at most", "circle-help"),
            ("10 more commits", "then the comparison\nof slide 2", "git-commit-horizontal"),
        ],
        strong=2,
        numbered=True,
    )
    d.save(path)


def _drills(path: Path) -> None:
    rows = [
        ("the object store, scaled to zero", 30.0, "30 s"),
        ("OpenFGA, scaled to zero", 31.0, "31 s"),
        ("the catalog, killed", 53.0, "53 s"),
        ("the bus, all 3 nodes, away for 70 s", 131.0, "131 s"),
        ("the issuer, cut off", 135.0, "135 s"),
        ("the secret store, sealed", 294.0, "294 s"),
    ]
    bars(path, rows, width=1600, name_w=470)


def _credential(path: Path) -> None:
    lanes = [
        ("The login in use", [Span(0, 60, "issued at minute 0, valid for 60"), Span(60, 75, "ended", bad=True)]),
        ("Its renewal", [Span(15, None, "due, and fails"), Span(30, None, "due again")]),
        ("The alert", [Span(30, 35, ""), Span(35, 75, "DatabaseCredentialNotRenewed fires", bad=True)]),
        ("The catalog", [Span(0, 60, "serves"), Span(60, 75, "503", bad=True)]),
    ]
    timeline(path, lanes, [(0, "0 min"), (15, "15"), (30, "30"), (45, "45"), (60, "60"), (75, "75 min")], lane_height=70)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _openfga_away(out / "12-openfga-away.svg")
    _circuit(out / "12-circuit.svg")
    _late_write(out / "12-late-write.svg")
    _noticed(out / "12-noticed.svg")
    _drain(out / "12-drain.svg")
    _signing(out / "12-signing.svg")
    _kill(out / "12-kill.svg")
    _drills(out / "12-drills.svg")
    _credential(out / "12-credential.svg")
