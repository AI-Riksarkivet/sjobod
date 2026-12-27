"""The diagrams of deck 10, `10-the-catalogs-records.md`."""

from collections.abc import Sequence
from pathlib import Path

from svgkit import GAP, HAIR, LABEL, MAGENTA, MUTED, RED, TINT, Diagram, Span, bars, timeline


def _entity(d: Diagram, x: float, y: float, w: float, name: str, columns: Sequence[tuple[str, str]], *, strong: bool = False) -> float:
    """Draw a table as its name over its columns, each a mark such as `PK` and a text. Returns the y of its lower edge."""
    h = 48 + 29 * len(columns) + 8
    border = MAGENTA if strong else HAIR
    d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#ffffff" stroke="{border}" stroke-width="{3 if strong else 2}"/>')
    d.front.append(f'<rect x="{x + 2}" y="{y + 2}" width="{w - 4}" height="38" rx="8" fill="{TINT}"/>')
    d.fits(name, 21, 600, w - 28)
    d.text(x + 14, y + 28, name, 21, weight=600)
    for index, (mark, column) in enumerate(columns):
        line = y + 68 + index * 29
        d.fits(column, 18, 400, w - 66)
        d.text(x + 14, line, mark, 15, weight=600, color=MAGENTA)
        d.text(x + 54, line, column, 18)
    return y + h


def _schema(path: Path) -> None:
    d = Diagram(1600, 670)
    _entity(d, 24, 16, 340, "projects", [("PK", "id")])
    _entity(d, 24, 150, 340, "warehouses", [("PK", "id"), ("FK", "project"), ("UQ", "bucket")])
    _entity(d, 24, 334, 340, "roles", [("PK", "id"), ("FK", "project"), ("UQ", "project, name")])
    _entity(d, 460, 16, 420, "label_definitions", [("PK", "id"), ("FK", "project, cascades"), ("UQ", "id, project")])
    _entity(d, 460, 334, 420, "labels", [("PK", "object_uuid, definition"), ("FK", "object_uuid, cascades"), ("FK", "definition, project, cascades")])
    _entity(
        d,
        1000,
        16,
        576,
        "governed_objects",
        [
            ("PK", "object_uuid"),
            ("", "kind: a table or a namespace"),
            ("UQ", "claimed_path"),
            ("", "name, protected, dropped_at, deadline"),
            ("", "owed_step, owed_by, owed_since, revision"),
        ],
        strong=True,
    )
    _entity(
        d,
        1000,
        334,
        576,
        "12 more children, deleted with their object",
        [
            ("", "contracts, data_directories, hidden_branches"),
            ("", "commit_turns, commit_pending, commit_authors"),
            ("", "commit_marks, committed_files, history_holds"),
            ("", "maintenance_due, _outcomes, cadence_stamps"),
        ],
    )
    # projects to its three kinds of children
    d.arrow([(194, 150), (194, 101 + GAP)])
    d.arrow([(24, 392), (8, 392), (8, 60), (24 - GAP, 60)])
    d.arrow([(460, 60), (364 + GAP, 60)])
    d.arrow([(670, 334), (670, 159 + GAP)])
    d.arrow([(880, 392), (940, 392), (940, 110), (1000 - GAP, 110)])
    d.arrow([(1288, 334), (1288, 217 + GAP)])
    d.group(24, 532, 1552, 126, "No foreign key: these outlive the table, or belong to none")
    d.text(48, 604, "provenance, provenance_links, provenance_declared, provenance_tables, events_owed, erasure_obligations, clone_endings,", 20)
    d.text(48, 636, "base_records, principals, declared_grants, maintenance_policies, idempotency_keys, timer_windows, schema_floor and more", 20)
    d.save(path)


def _claims(path: Path) -> None:
    lanes = [
        (
            "imports/audio",
            [Span(24, 48, ""), Span(48, 352, "holds its own key exclusively, writes the row, COMMIT", strong=True)],
        ),
        ("imports/audio/part-1", [Span(65, 354, "waits for the key of research/imports/audio"), Span(354.5, None, "409, overlaps", bad=True)]),
        ("imports/text", [Span(110, None, "claimed in 10 ms, no wait")]),
    ]
    timeline(path, lanes, [(0, "0 ms"), (100, "100"), (200, "200"), (300, "300"), (400, "400 ms")], lane_height=78)


def _protect_or_drop(path: Path) -> None:
    lanes = [
        ("A: protect it", [Span(12, 277, "UPDATE 1, then COMMIT at 277 ms", strong=True)]),
        ("B: drop it", [Span(26, 277, "the same UPDATE waits: Lock, transactionid"), Span(278, None, "UPDATE 0", bad=True)]),
        ("The row", [Span(12, 277, "protected = false, as committed"), Span(277, 340, "true", strong=True)]),
    ]
    timeline(path, lanes, [(0, "0 ms"), (100, "100"), (200, "200"), (277, "277"), (340, "340 ms")], lane_height=78)


def _owed_step(path: Path) -> None:
    d = Diagram(1600, 470)
    d.state(40, 180, 300, "standing", "owed_step null")
    d.state(640, 180, 340, "owed_step = drop", "dropped_at is set", strong=True)
    d.state(1260, 180, 300, "in the trash", "owed_step null", end=True)
    d.state(640, 380, 340, "owed_step = undrop", "the name is put back", strong=True)
    d.state(1260, 380, 300, "owed_step = release", "grants are revoked", strong=True)
    d.arrow([(340, 217), (640 - GAP, 217)], "1  mark, in one UPDATE")
    d.arrow([(980, 217), (1260 - GAP, 217)], "2, 3  name out, confirm")
    d.arrow([(1330, 254), (1330, 340), (1120, 340), (1120, 417), (980 + GAP, 417)])
    d.pill((1200, 302), "undrop, before the deadline")
    d.arrow([(640, 417), (190, 417), (190, 254 + GAP)], "name back, confirm")
    d.arrow([(1470, 254), (1470, 380 - GAP)])
    d.pill((1482, 316), "deadline")
    d.arrow([(810, 180), (810, 70), (1410, 70), (1410, 180 - GAP)], "the request died: catalog-owed-steps, 15 min later, takes steps 2 and 3", dashed=True)
    d.save(path)


def _timers(path: Path) -> None:
    lanes = [
        ("pod-1", [Span(30, 531, "works"), Span(2028, None, "elsewhere"), Span(4030, None, "elsewhere"), Span(6031, 6532, "works")]),
        ("pod-2", [Span(106, None, "elsewhere"), Span(2030, None, "elsewhere"), Span(4033, None, "elsewhere"), Span(6032, None, "elsewhere")]),
        ("pod-3", [Span(906, None, "elsewhere"), Span(2028, 2530, "works"), Span(4033, 4534, "works"), Span(6034, None, "elsewhere")]),
    ]
    for _, spans in lanes:
        for span in spans:
            span.strong = span.end is not None
    timeline(path, lanes, [(-400, ""), (0, "window 1"), (2000, "window 2"), (4000, "window 3"), (6000, "window 4"), (7200, "")], lane_height=76)


def _migrations(path: Path) -> None:
    lanes = [
        ("Another session", [Span(0, 13.1, "holds a lock on sjobod.provenance")]),
        ("First Job", [Span(1.4, 12.1, "holds the advisory lock, waits for provenance"), Span(12.1, None, "exit 1", bad=True)]),
        ("Second Job", [Span(4.2, 13.1, "waits for the advisory lock, then for provenance"), Span(13.7, None, "exit 0")]),
        ("Revision", [Span(0, 13.6, "0047, floor 0032"), Span(13.6, 16, "0049", strong=True)]),
    ]
    timeline(path, lanes, [(0, "0 s"), (4, "4"), (8, "8"), (12, "12"), (16, "16 s")], lane_height=74)


def _login(path: Path) -> None:
    lanes = [
        ("Login 1", [Span(0, 60, "VALID UNTIL minute 60")]),
        ("Login 2", [Span(15, 75, "issued at the refresh, minute 15")]),
        (
            "A connection",
            [Span(8, 23, "15 min", strong=True), Span(23, 38, "15 min", strong=True), Span(38, 53, "15 min", strong=True), Span(53, 68, "15 min", strong=True)],
        ),
        ("It logs in as", [Span(8, 23, "login 1"), Span(23, 38, "login 2"), Span(38, 53, "login 3"), Span(53, 68, "login 4")]),
    ]
    timeline(path, lanes, [(0, "0 min"), (15, "15"), (30, "30"), (45, "45"), (60, "60"), (75, "75 min")], lane_height=70)


def _reads(path: Path) -> None:
    rows = [
        ("steps owed, with governed_objects_owed", 3.0, "3 pages, 0.015 ms"),
        ("the same, index dropped", 2667.0, "2,667 pages, 11.3 ms"),
        ("does a path overlap?", 10.0, "10 pages, 0.011 ms"),
        ("100 of a namespace's 999 tables", 1017.0, "1,017 pages, 0.96 ms"),
        ("the same, index dropped", 2705.0, "2,705 pages, 16.0 ms"),
    ]
    bars(path, rows, width=1600, name_w=470)


def _restored(path: Path) -> None:
    d = Diagram(1600, 380)
    for x, title, rows, versions, lost in (
        (24, "The store is older than the database", "Postgres, Friday", "store, Monday", "rows that name versions and files which are gone"),
        (816, "The store is newer than the database", "Postgres, Monday", "store, Friday", "versions that nobody is recorded as having written"),
    ):
        d.group(x, 8, 760, 360, title)
        for index, (label, reach) in enumerate(((rows, 5 if "Friday" in rows else 3), (versions, 5 if "Friday" in versions else 3))):
            y = 110 + index * 90
            d.text(x + 28, y + 7, label, 20, weight=600)
            for number in range(5):
                centre = x + 300 + number * 98
                there = number < reach
                d.front.append(
                    f'<circle cx="{centre}" cy="{y}" r="26" fill="{MAGENTA if there else "#ffffff"}" stroke="{MAGENTA if there else RED}" stroke-width="3"/>'
                )
                d.text(centre, y + 7, f"v{number + 1}" if there else "?", 20, weight=600, color="#ffffff" if there else RED, middle=True)
        d.text(x + 28, 290, lost, 21, weight=600, color=LABEL)
        note = "an empty location is reported as absent_datasets" if "older" in title else "readable, counted as unauthored, never announced"
        d.text(x + 28, 326, note, 19, color=MUTED)
    d.save(path)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _schema(out / "10-schema.svg")
    _claims(out / "10-claims.svg")
    _protect_or_drop(out / "10-protect-or-drop.svg")
    _owed_step(out / "10-owed-step.svg")
    _timers(out / "10-timers.svg")
    _migrations(out / "10-migrations.svg")
    _login(out / "10-login.svg")
    _reads(out / "10-reads.svg")
    _restored(out / "10-restored.svg")
