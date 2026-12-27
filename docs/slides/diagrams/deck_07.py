"""The diagrams of deck 7, `07-provenance-and-events.md`."""

from pathlib import Path

from svgkit import GAP, MAGENTA, MUTED, NEUTRAL, RED, TINT, Diagram, Message, Span, bars, sequence, timeline


def _order(path: Path) -> None:
    actors = [
        ("Client", "workflow", True),
        ("Catalog", "door-open", False),
        ("Postgres", "database", True),
        ("S3 store", "archive", True),
        ("NATS", "radio", True),
    ]
    rows = [
        Message("Client", "Catalog", "insert, inputs: recordings@2"),
        Message("Catalog", "Postgres", "provenance_declared"),
        Message("Catalog", "S3 store", "PUT the manifest of version 7, If-None-Match: *", strong=True),
        "One transaction",
        Message("Catalog", "Postgres", "events_owed"),
        Message("Catalog", "Postgres", "provenance, links, tables"),
        "Then the bus",
        Message("Catalog", "NATS", "publish lineage.events.v1"),
        Message("Catalog", "Postgres", "events_owed: sent"),
        Message("Catalog", "Client", '200 {"version": 7}', reply=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _lost(path: Path) -> None:
    lanes = [
        ("The write", [Span(0.2, None, "committed, then the catalog dies", bad=True)]),
        ("The declaration", [Span(0.2, 24, "an erasure finds words", strong=True)]),
        ("Link and event", [Span(1.2, 14, "missing: not upstream, not on the feed", bad=True), Span(14.1, 24, "there", strong=True)]),
        ("The reconciler", [Span(4, None, "too young: under 10 min"), Span(14, None, "no provenance row: announce")]),
    ]
    timeline(path, lanes, [(0, "0 min"), (4, "4"), (10, "10"), (14, "14"), (24, "24 min")], lane_height=66)


def _walk_cost(path: Path) -> None:
    rows = [("10 derived tables", 49, "49 ms"), ("100", 115, "115 ms"), ("499", 366, "366 ms"), ("2,000, answered with 500", 370, "370 ms")]
    bars(path, rows, width=1280, name_w=330, strong=3)


def _two_readers(path: Path) -> None:
    d = Diagram(1780, 246)
    for x, who, hidden in ((20, "Alice", False), (902, "Bob", True)):
        d.group(x, 8, 858, 230, f"What {who} is shown", "user")
        d.card(x + 20, 84, 232, "words", "asked about", "table-2", strong=True)
        if hidden:
            d.back.append(
                f'<rect x="{x + 302}" y="84" width="244" height="96" rx="14" fill="#ffffff" stroke="{MUTED}" stroke-width="2" stroke-dasharray="7 6"/>'
            )
            d.text(x + 424, 139, "left out", 22, color=MUTED, middle=True)
        else:
            d.card(x + 302, 84, 244, "segments", "depth 1", "table-2")
        d.card(x + 596, 84, 254, "recordings", "depth null" if hidden else "depth 2", "table-2")
        for start in (x + 252, x + 546):
            d.arrow([(start, 132), (start + 50 - GAP, 132)], dashed=hidden)
        d.text(x + 429, 218, "links: none, complete: false" if hidden else "two links, complete: true", 22, middle=True)
    d.save(path)


def _rotation(path: Path) -> None:
    lanes = [
        ("Published list", [Span(-1.5, 0, "old"), Span(0.03, 8, "new, old", strong=True)]),
        ("The seed", [Span(-1.5, 0.25, "old"), Span(0.28, 8, "new", strong=True)]),
        ("Signer signs with", [Span(-1.5, 5.25, "old, until it reads the seed again"), Span(5.28, 8, "new", strong=True)]),
        ("A reader's copy", [Span(-1.5, 1, "old: up to 60 s behind"), Span(1.03, 8, "new, old: both signatures can be checked", strong=True)]),
    ]
    timeline(path, lanes, [(-1.5, "before"), (0, "0"), (1, "1 min"), (5.25, "5 min"), (8, "")], lane_height=62)


def _feed(path: Path) -> None:
    actors = [
        ("Follower", "workflow", True),
        ("Catalog", "door-open", False),
        ("Stream LINEAGE", "radio", True),
        ("Secret store", "archive", True),
        ("OpenFGA", "shield-check", True),
    ]
    rows = [
        Message("Follower", "Catalog", "since=0"),
        Message("Catalog", "Stream LINEAGE", "direct get after 0"),
        Message("Stream LINEAGE", "Catalog", "messages 1 to 11", reply=True),
        "For each message: parse, match the filter, check the signature",
        Message("Catalog", "Secret store", "the signer's public keys, kept for a minute"),
        "For the page: may this caller see every table each event names?",
        Message("Catalog", "OpenFGA", "batch-check can_get_metadata, HIGHER_CONSISTENCY"),
        Message("OpenFGA", "Catalog", "segments no; recordings and words yes", reply=True),
        Message("Catalog", "Follower", "1, 2, 5; cursor 11", reply=True, strong=True),
        Message("Follower", "Follower", "saves 11"),
    ]
    sequence(path, actors, rows, row_height=48)


def _message(path: Path) -> None:
    d = Diagram(1600, 268)
    d.state(20, 34, 230, "read", "from the stream")
    d.state(400, 34, 250, "parsed", "and asked for")
    d.state(800, 34, 250, "verified", "remembered")
    d.state(1250, 34, 320, "served", "every table visible", strong=True, end=True)
    d.arrow([(250, 71), (400 - GAP, 71)])
    d.arrow([(650, 71), (800 - GAP, 71)])
    d.arrow([(1050, 71), (1250 - GAP, 71)])
    below = (
        (20, 230, "passed over", "no event, not asked for", False),
        (400, 250, "passed over", "signature refused", True),
        (1250, 320, "hidden", "one table is not", False),
    )
    for x, w, name, sub, bad in below:
        d.state(x, 178, w, name, sub, bad=bad, end=True)
        d.arrow([(x + w / 2, 108), (x + w / 2, 178 - GAP)])
    d.state(800, 178, 250, "the page ends", "keys not readable")
    d.arrow([(600, 108), (600, 142), (925, 142), (925, 178 - GAP)], dashed=True)
    d.save(path)


def _cursor(path: Path) -> None:
    d = Diagram(1600, 150)
    left, step = 60, 88
    for number in range(1, 18):
        x = left + (number - 1) * step
        gone = number <= 4
        fill = "#ffffff" if gone else NEUTRAL if number == 16 else TINT
        edge = MUTED if gone or number == 16 else MAGENTA
        dash = ' stroke-dasharray="5 5"' if gone else ""
        d.front.append(f'<rect x="{x}" y="50" width="{step - 14}" height="52" rx="8" fill="{fill}" stroke="{edge}" stroke-width="2"{dash}/>')
        d.text(x + (step - 14) / 2, 83, str(number), 21, weight=600, color=MUTED if gone or number == 16 else MAGENTA, middle=True)
    d.text(left, 134, "expired", 19, color=MUTED)
    d.text(left + 4 * step, 134, "the oldest left", 19)
    d.text(left + 15 * step - 20, 134, "refused", 19, color=MUTED)
    d.text(left + 16 * step + 4, 34, "the end", 19)
    mark = left + 2 * step - 7
    d.front.append(f'<line x1="{mark}" y1="40" x2="{mark}" y2="110" stroke="{RED}" stroke-width="4"/>')
    d.text(mark, 30, "since=2", 20, weight=600, color=RED, middle=True)
    d.save(path)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _order(out / "07-order.svg")
    _lost(out / "07-lost.svg")
    _walk_cost(out / "07-walk-cost.svg")
    _two_readers(out / "07-two-readers.svg")
    _rotation(out / "07-rotation.svg")
    _feed(out / "07-feed.svg")
    _message(out / "07-message.svg")
    _cursor(out / "07-cursor.svg")
