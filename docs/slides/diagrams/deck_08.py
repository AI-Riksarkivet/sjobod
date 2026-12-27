"""The diagrams of deck 8, "How a table ages": the measurements, a pass, the versions that stay, the races, the trash and the orphan check."""

from collections.abc import Sequence
from pathlib import Path

from svgkit import DOTTED, GAP, HAIR, INK, MAGENTA, MUTED, NEUTRAL, RED, TINT, Diagram, Message, Span, bars, sequence, timeline


#: Fragments, reads and milliseconds of a cold scan of one column, 200,000 rows, pylance 15.0.0 on a local disk.
SCANS = ((1, 4, 2.6), (10, 31, 3.7), (50, 153, 7.3), (100, 303, 12.5), (250, 753, 35.1), (500, 1503, 70.9))


def _loop(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(16, 12, 500, 476, "Any writer", "workflow", outside=True)
    d.group(548, 12, 500, 476, "Sjöbod", "warehouse")
    d.group(1080, 12, 504, 476, "Your compute", "server", outside=True)
    d.card(44, 74, 444, "Commits", "every write is a version", "git-commit-horizontal", outside=True)
    d.card(576, 74, 444, "A pass", "measures one table", "search")
    d.card(576, 224, 444, "Cleans up", "old versions, dead files", "brush-cleaning", strong=True)
    d.card(576, 374, 444, "The due list", "what is worth doing", "list-checks", strong=True)
    d.card(1108, 374, 448, "A job", "compact, optimize_indices", "refresh-cw", outside=True)
    d.arrow([(488, 122), (576 - GAP, 122)], "event")
    d.arrow([(798, 170), (798, 224 - GAP)])
    d.arrow([(798, 320), (798, 374 - GAP)])
    d.arrow([(1020, 422), (1108 - GAP, 422)], "GET")
    d.arrow([(1332, 374), (1332, 122), (1020 + GAP, 122)], "commits through the catalog", at=(1332, 250))
    d.save(path)


def _panel(d: Diagram, x: float, title: str, points: Sequence[tuple[float, float, str]], top: float, grid: Sequence[tuple[float, str]]) -> None:
    """One line chart, 760 wide, over the number of fragments."""
    left, right, floor, ceiling = x + 80, x + 690, 372.0, 84.0

    def at(fragments: float, value: float) -> tuple[float, float]:
        return left + (right - left) * fragments / 500, floor - (floor - ceiling) * value / top

    d.text(x + 10, 34, title, 23, weight=600)
    for value, label in grid:
        y = at(0, value)[1]
        d.back.append(f'<line x1="{left}" y1="{y}" x2="{right}" y2="{y}" stroke="{HAIR}" stroke-width="1.5"/>')
        d.text(x + 14, y + 6, label, 18, color=MUTED)
    placed = [(*at(fragments, value), label) for fragments, value, label in points]
    path = "M" + " L".join(f"{px},{py}" for px, py, _ in placed)
    d.back.append(f'<path d="{path}" fill="none" stroke="{MAGENTA}" stroke-width="3.5" stroke-linejoin="round"/>')
    for px, py, label in placed:
        d.front.append(f'<circle cx="{px}" cy="{py}" r="7" fill="{MAGENTA}" stroke="#ffffff" stroke-width="2"/>')
        if label:
            d.halo(px - 12, py - 16, label, 20, weight=600, middle=True)
    for fragments in (1, 100, 250, 500):
        d.text(at(fragments, 0)[0], floor + 30, str(fragments), 18, color=MUTED, middle=True)
    d.text((left + right) / 2, floor + 62, "fragments", 18, color=MUTED, middle=True)


def _scan_cost(path: Path) -> None:
    d = Diagram(1600, 446)
    labelled = (1, 100, 250, 500)
    reads = [(f, r, f"{r:,}" if f in labelled else "") for f, r, _ in SCANS]
    times = [(f, ms, f"{ms} ms" if f in labelled else "") for f, _, ms in SCANS]
    _panel(d, 10, "Read requests for one scan of one column", reads, 1600, ((0, "0"), (500, "500"), (1000, "1,000"), (1500, "1,500")))
    _panel(d, 830, "Time of the same scan, on a local disk", times, 80, ((0, "0"), (25, "25"), (50, "50"), (75, "75")))
    d.save(path)


def _storage(path: Path) -> None:
    rows = [
        ("after 500 appends", 71.5, "71.5 MB in 1,505 files"),
        ("indices updated, compacted", 111.6, "111.6 MB in 516 files"),
        ("old versions cleaned up", 55.0, "55.0 MB in 6 files"),
    ]
    bars(path, rows, strong=2)


def _wake(path: Path) -> None:
    actors = [
        ("Catalog", "door-open", False),
        ("NATS JetStream", "radio", True),
        ("Worker A", "brush-cleaning", False),
        ("Worker B", "brush-cleaning", False),
    ]
    rows = [
        "a burst of commits",
        Message("Catalog", "NATS JetStream", "commit event"),
        Message("NATS JetStream", "Worker A", "commit event"),
        Message("Worker A", "NATS JetStream", "hold a pass, +300 s", "MAINTENANCE_SCHEDULES, one per table"),
        "five minutes later",
        Message("NATS JetStream", "Worker A", "the schedule fires"),
        Message("Worker A", "NATS JetStream", "queue the table's task", "refused if the table has one already"),
        Message("NATS JetStream", "Worker B", "the task, leased for 60 s"),
        Message("Worker B", "Worker B", "the pass", "heartbeat every 20 s renews the lease", strong=True),
        Message("Worker B", "NATS JetStream", "schedule the next pass, then ack"),
    ]
    sequence(path, actors, rows, row_height=46)


def _pass(path: Path) -> None:
    lanes = [
        ("Reads", [Span(0, 89, "rows"), Span(89, 335, "open, count"), Span(356, 620, "open again, count"), Span(902, 1019, "list")]),
        ("Deletes", [Span(651, 885, "list, delete 42 files", strong=True)]),
        ("The history hold", [Span(624, 893, "reclaim", strong=True)]),
        ("Rows written", [Span(918, None, "due"), Span(1031, None, "outcome")]),
    ]
    timeline(path, lanes, [(0, "0 ms"), (200, "200"), (400, "400"), (600, "600"), (800, "800"), (1040, "1,040 ms")], lane_height=78)


def _versions(path: Path) -> None:
    d = Diagram(1600, 330)
    kept = {4: "tag", 7: "branch", 10: "in use", 11: "last 2", 12: "last 2"}
    notes = {4: ["reviewed"], 7: ["relabel was", "cut here"], 10: ["replaced", "6 min ago"], 11: ["retain_", "versions: 2"], 12: ["the latest"]}
    w, gap = 112, 18
    for version in range(1, 13):
        x = 28 + (version - 1) * (w + gap)
        reason = kept.get(version)
        fill, border, ink = (MAGENTA, MAGENTA, "#ffffff") if reason else (NEUTRAL, DOTTED, MUTED)
        dash = "" if reason else ' stroke-dasharray="6 6"'
        d.front.append(f'<rect x="{x}" y="70" width="{w}" height="96" rx="14" fill="{fill}" stroke="{border}" stroke-width="2"{dash}/>')
        d.text(x + w / 2, 128, f"v{version}", 28, weight=600, color=ink, middle=True)
        if reason:
            d.text(x + w / 2, 204, reason, 21, weight=600, middle=True)
            for index, line in enumerate(notes[version]):
                d.text(x + w / 2, 234 + index * 26, line, 18, color=MUTED, middle=True)
    d.text(28, 42, "older", 20, color=MUTED)
    d.text(1572 - 58, 42, "newer", 20, color=MUTED)
    d.text(28, 312, "Dashed: the policy lets these 7 go. 7 is fewer than minVersionsToExpire, 20, so this pass deletes none of them.", 21, weight=600)
    d.save(path)


def _tag_race(path: Path) -> None:
    d = Diagram(1600, 456)

    def lane(y: float, name: str) -> None:
        d.text(40, y + 32, name, 20, weight=600)
        d.back.append(f'<line x1="250" y1="{y + 25}" x2="1560" y2="{y + 25}" stroke="{DOTTED}" stroke-width="2"/>')

    def block(x: float, y: float, w: float, label: str, fill: str, ink: str) -> None:
        d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="50" rx="8" fill="{fill}"/>')
        d.fits(label, 18, 600, w - 14)
        d.text(x + w / 2, y + 32, label, 18, weight=600, color=ink, middle=True)

    d.group(16, 8, 1568, 206, "Lance alone")
    lane(66, "Cleanup")
    block(280, 66, 230, "reads tags: none", TINT, INK)
    block(800, 66, 260, "deletes version 3", MAGENTA, "#ffffff")
    lane(138, "Tag writer")
    block(540, 138, 230, "tags version 3: ok", TINT, INK)
    block(1090, 138, 440, "the tag names a deleted version", RED, "#ffffff")

    d.group(16, 238, 1568, 206, "With a hold in sjobod.history_holds")
    lane(296, "Cleanup")
    block(280, 296, 160, "hold: reclaim", MAGENTA, "#ffffff")
    block(460, 296, 200, "reads tags: none", TINT, INK)
    block(800, 296, 260, "deletes version 3", MAGENTA, "#ffffff")
    block(1080, 296, 150, "releases it", MAGENTA, "#ffffff")
    lane(368, "Tag writer")
    block(690, 368, 170, "409, code 14", RED, "#ffffff")
    block(1250, 368, 280, "tries again: decided anew", TINT, INK)
    d.save(path)


def _conflict(path: Path) -> None:
    job = [
        Span(0.35, 3.3, "rewrites 24 fragments of v26"),
        Span(3.6, 4.4, "commits", strong=True),
        Span(6.3, 8.3, "rewrites v32"),
        Span(8.6, 9.6, "refused", bad=True),
        Span(10, 11.6, "plans anew", strong=True),
    ]
    versions = ((0.35, "v26"), (1.8, "v27"), (4.4, "v28, v29"), (6.3, "v32"), (7.3, "v33"), (9.6, "v34"), (11.6, "v35, v36"))
    fragments = ((0.35, "24"), (1.8, "25"), (4.4, "2"), (6.3, "5"), (9.6, "5"), (11.6, "3"))
    lanes = [
        ("Bob's job", job),
        ("Alice", [Span(1.8, None, "appends"), Span(7.3, None, "deletes a row")]),
        ("Versions", [Span(at, None, label) for at, label in versions]),
        ("Fragments", [Span(at, None, label) for at, label in fragments]),
    ]
    timeline(path, lanes, [(0, "time, not to scale"), (12, "")], lane_height=76)


def _trash(path: Path) -> None:
    d = Diagram(1600, 490)
    d.state(30, 70, 300, "live", "dropped_at is empty")
    d.state(560, 70, 380, "in the trash", "dropped_at, deadline", strong=True)
    d.state(1190, 70, 380, "released", "released_at is set")
    d.state(1190, 330, 380, "ended", "row and files are gone", end=True)
    d.state(560, 330, 380, "in the trash, owed", "owed_step: drop, undrop, release")
    d.arrow([(330, 92), (560 - GAP, 92)], "drop", at=(445, 92))
    d.arrow([(560, 124), (330 + GAP, 124)], "undrop", at=(445, 124 + 4))
    d.arrow([(940, 107), (1190 - GAP, 107)], "deadline", at=(1065, 107))
    d.arrow([(1380, 144), (1380, 330 - GAP)], "purge")
    d.arrow([(690, 144), (690, 330 - GAP)], "the request died", at=(690, 214))
    d.arrow([(810, 330), (810, 144 + GAP)], "a timer finishes it", at=(810, 268))
    d.text(560, 440, "An owed step blocks the release.", 20, color=MUTED)
    d.text(1190, 440, "The purge is off by default.", 20, color=MUTED)
    d.text(30, 180, "The files have not moved. An", 20, color=MUTED)
    d.text(30, 208, "undrop gives the name back.", 20, color=MUTED)
    d.save(path)


def _orphans(path: Path) -> None:
    d = Diagram(1600, 326)
    d.back.append(f'<line x1="40" y1="180" x2="1560" y2="180" stroke="{INK}" stroke-width="2.5"/>')
    d.front.append(f'<rect x="40" y="150" width="560" height="60" rx="8" fill="{NEUTRAL}"/>')
    d.front.append(f'<rect x="600" y="150" width="500" height="60" rx="8" fill="{MAGENTA}"/>')
    d.front.append(f'<rect x="1100" y="150" width="460" height="60" rx="8" fill="{TINT}"/>')
    d.text(320, 187, "Lance's own cleanup lists it", 21, weight=600, color=MUTED, middle=True)
    d.text(850, 187, "Sjöbod deletes it", 21, weight=600, color="#ffffff", middle=True)
    d.text(1330, 187, "nobody touches it", 21, weight=600, middle=True)
    for x, first, second in ((600, "the floor", "commit time of the oldest version kept"), (1100, "7 days ago", "unreferencedGraceSeconds"), (1560, "now", "")):
        d.back.append(f'<line x1="{x}" y1="112" x2="{x}" y2="226" stroke="{INK}" stroke-width="2"/>')
        anchor = x if x < 1500 else 1530
        d.text(anchor, 68 if second else 98, first, 22, weight=600, middle=True)
        d.text(anchor, 98, second, 18, color=MUTED, middle=True)
    d.text(40, 98, "written long ago", 20, color=MUTED)
    d.text(40, 262, "When was the unreferenced file in _transactions or _deletions written?", 22, weight=600)
    d.text(40, 296, "Age is the store's stamp against the store's own clock.", 20, color=MUTED)
    d.save(path)


def draw(out: Path) -> None:
    """Write deck 8's diagrams into `out`."""
    _loop(out / "08-loop.svg")
    _scan_cost(out / "08-scan-cost.svg")
    _storage(out / "08-storage.svg")
    _wake(out / "08-wake.svg")
    _pass(out / "08-pass.svg")
    _versions(out / "08-versions.svg")
    _tag_race(out / "08-tag-race.svg")
    _conflict(out / "08-conflict.svg")
    _trash(out / "08-trash.svg")
    _orphans(out / "08-orphans.svg")
