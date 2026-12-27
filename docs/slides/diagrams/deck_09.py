"""The diagrams of deck 9, "Erasing a person": who holds the rows, the rounds of a job, the obligation's states and the release of pins."""

from pathlib import Path

from svgkit import DOTTED, GAP, HAIR, INK, MAGENTA, MUTED, NEUTRAL, RED, TINT, Diagram, Message, Span, sequence, timeline


def _holders(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(16, 12, 1036, 476, "Files of the table: the catalog reads and cleans them", "warehouse")
    d.group(1076, 12, 508, 476, "Elsewhere: it names them", "globe", outside=True)
    d.card(44, 70, 476, "The branch heads", "rows a query returns", "eye", strong=True)
    d.card(548, 70, 476, "Behind a deletion file", "hidden, still in the data file", "file-text")
    d.card(44, 200, 476, "Index files", "a copy of the keys", "search")
    d.card(548, 200, 476, "Old versions", "each names the old files", "layers")
    d.card(44, 330, 476, "Tags", "keep one old version", "tag")
    d.card(548, 330, 476, "Branches", "keep where they were cut", "git-branch")
    d.card(1104, 70, 452, "Derived tables", "rows of their own", "table-2", outside=True)
    d.card(1104, 200, 452, "Clones", "read this table's files", "copy", outside=True)
    d.card(1104, 330, 452, "External files", "a row only points at them", "image", outside=True)
    d.save(path)


def _flow(path: Path) -> None:
    actors = [
        ("Alice, an owner", "user", True),
        ("Catalog", "door-open", False),
        ("Table's files", "database", True),
        ("Bob's job", "workflow", True),
    ]
    rows = [
        Message("Alice, an owner", "Catalog", "POST …/erasure", "the predicate; needs can_drop"),
        Message("Catalog", "Alice, an owner", "202, an obligation's id", reply=True),
        "repeated until nothing is left",
        Message("Bob's job", "Table's files", "deletes, compacts, drops the index", "on main and on every branch"),
        Message("Bob's job", "Catalog", "POST …/verify", "the predicate again; needs can_maintain"),
        Message("Catalog", "Table's files", "reads every version", "deletes old ones, once a head is clean", strong=True),
        Message("Catalog", "Bob's job", "200: what still holds the rows", reply=True),
        "when nothing is left, or only tags and branches that get 7 days",
        Message("Catalog", "Catalog", "state = released", "and the digest of the predicate is deleted"),
    ]
    sequence(path, actors, rows, row_height=46)


#: What each version answers in each round of the captured job: q returned by a query, h hidden, i only an index, c clean, "" absent.
ROUNDS = (
    ("recorded", "4 of 15", {"main@1": "q", "main@2": "q", "main@3": "q", "relabel@3": "q"}),
    ("rows deleted", "4 of 19", {"main@1": "q", "main@2": "q", "main@3": "q", "main@4": "h", "relabel@3": "q"}),
    ("compacted", "4 of 26", {"main@1": "q", "main@2": "q", "main@3": "q", "main@4": "h", "main@5": "h", "main@6": "i", "relabel@3": "q"}),
    ("index dropped", "4 of 28", {"main@1": "q", "main@2": "q", "main@3": "q", "main@4": "h", "main@5": "h", "main@6": "i", "main@7": "c", "relabel@3": "q"}),
    (
        "verified; branch done",
        "4 of 27",
        {"main@2": "q", "main@3": "q", "main@7": "c", "relabel@3": "q", "relabel@4": "h", "relabel@5": "h", "relabel@6": "h", "relabel@7": "c"},
    ),
    ("verified again", "0 of 8", {"main@7": "c", "relabel@7": "c"}),
)


def _rounds(path: Path) -> None:
    versions = [*(f"main@{n}" for n in range(1, 8)), *(f"relabel@{n}" for n in range(3, 8))]
    row_h, top, left, col = 38, 58, 210, 228
    d = Diagram(1600, top + row_h * len(versions) + 62)
    looks = {
        "q": (RED, "#ffffff", "a query returns it"),
        "h": (MAGENTA, "#ffffff", "hidden in the file"),
        "i": (TINT, INK, "in the index"),
        "c": (NEUTRAL, MUTED, "clean"),
    }
    for index, version in enumerate(versions):
        d.text(24, top + index * row_h + 26, version, 20, weight=600)
        d.back.append(f'<line x1="20" y1="{top + (index + 1) * row_h}" x2="1580" y2="{top + (index + 1) * row_h}" stroke="{HAIR}" stroke-width="1"/>')
    bottom = top + row_h * len(versions)
    for step, (name, files, answers) in enumerate(ROUNDS):
        x = left + step * col
        d.fits(name, 20, 600, col - 6)
        d.text(x + col / 2, 34, name, 20, weight=600, middle=True)
        for index, version in enumerate(versions):
            if answer := answers.get(version):
                fill, ink, label = looks[answer]
                d.front.append(f'<rect x="{x + 6}" y="{top + index * row_h + 4}" width="{col - 12}" height="{row_h - 8}" rx="6" fill="{fill}"/>')
                d.text(x + col / 2, top + index * row_h + 25, label, 17, weight=600, color=ink, middle=True)
        d.text(x + col / 2, bottom + 38, files, 22, weight=600, color=MAGENTA if files.startswith("0") else INK, middle=True)
    d.text(24, bottom + 38, "files holding it", 20, weight=600)
    d.save(path)


def _states(path: Path) -> None:
    d = Diagram(1600, 440)
    d.state(30, 60, 330, "open", "predicate_digest is set", strong=True)
    d.state(600, 60, 400, "released", "digest null, release null", end=True)
    d.state(600, 290, 400, "released, pins left", "a row in erasure_releases")
    d.state(1240, 290, 330, "released", "that row is deleted", end=True)
    d.arrow([(360, 97), (600 - GAP, 97)], "verify: nothing left", at=(474, 97))
    d.arrow([(290, 134), (290, 327), (600 - GAP, 327)], "verify: only pins left", at=(446, 327))
    d.arrow([(1000, 327), (1240 - GAP, 327)], "7 days, the timer", at=(1118, 327))
    d.arrow([(190, 134), (190, 196), (90, 196), (90, 134 + GAP)])
    d.text(40, 232, "verify: something", 20, color=MUTED)
    d.text(40, 260, "is left", 20, color=MUTED)
    d.text(1030, 88, "a derived write declared before it but found", 20, color=MUTED)
    d.text(1030, 116, "later goes into late_derived; same state", 20, color=MUTED)
    d.text(600, 396, "The tag or branch still keeps the rows' bytes here.", 20, color=MUTED)
    d.save(path)


def _grace(path: Path) -> None:
    lanes = [
        ("The catalog", [Span(0, None, "verify: released"), Span(7, None, "timer: tag deleted, branch recreated")]),
        ("Owners", [Span(0, 7, "told by an event; may copy rows out")]),
        ("Tag and branch", [Span(0, 7, "keep main@3", strong=True)]),
        ("The rows' bytes", [Span(0, 9.2, "in 1 data file", bad=True), Span(9.2, 10, "gone")]),
        ("Somebody", [Span(9.2, None, "maintenance/run")]),
    ]
    timeline(path, lanes, [(0, "day 0"), (6, "day 6"), (7, "day 7"), (10, "later")], width=1250, lane_height=56)


def _tick(path: Path) -> None:
    actors = [("The timer", "clock", False), ("Postgres", "database", True), ("The store", "warehouse", True)]
    rows = [
        Message("The timer", "Postgres", "SELECT … WHERE due_at <= now", "then note the attempt and take the history hold"),
        Message("The timer", "Postgres", "claim it, then write the plan", "phase = deleting, tags, branches and their versions", strong=True),
        Message("The timer", "Postgres", "INSERT the events it will owe"),
        Message("The timer", "The store", "delete the tag, then the branch"),
        Message("The timer", "Postgres", "phase = recreating", strong=True),
        Message("The timer", "The store", "create the branch at main's head", "PUT _refs/branches/relabel.json, If-None-Match: *"),
        Message("The timer", "The timer", "publishes 3 events on the bus"),
        Message("The timer", "Postgres", "DELETE the release's row", "202 ms after the start", strong=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _derived(path: Path) -> None:
    d = Diagram(1600, 330)
    d.card(24, 40, 460, "recordings", "bronze, the source", "music", strong=True)
    d.card(570, 40, 460, "segments", "silver, written from it", "table-2")
    d.card(1116, 40, 460, "a third table", "written from segments", "table-2")
    d.arrow([(484, 88), (570 - GAP, 88)])
    d.arrow([(1030, 88), (1116 - GAP, 88)])
    for x, name, sub in ((24, "ffd28dd9", "follows: null"), (570, "d2f537b9", "follows: ffd28dd9"), (1116, "its own", "follows: either of them")):
        d.card(x, 212, 460, name, sub, "list-checks")
        d.arrow([(x + 230, 136), (x + 230, 212 - GAP)], "an obligation", at=(x + 230, 172))
    d.arrow([(570, 260), (484 + GAP, 260)])
    d.arrow([(1116, 260), (1030 + GAP, 260)])
    d.save(path)


def _threshold(path: Path) -> None:
    d = Diagram(1600, 330)
    left, width, floor, tall = 90, 73, 262, 200
    for n in range(1, 21):
        x = left + (n - 1) * width
        last = n == 20
        height = tall * n / 20
        dash = "" if last else ' stroke-dasharray="5 5"'
        fill, border = (MAGENTA, MAGENTA) if last else (NEUTRAL, DOTTED)
        d.front.append(
            f'<rect x="{x}" y="{floor - height}" width="{width - 14}" height="{height}" rx="4" fill="{fill}" stroke="{border}" stroke-width="1.5"{dash}/>'
        )
        d.text(x + (width - 14) / 2, floor + 28, str(n), 18, color=MUTED, middle=True)
        d.text(x + (width - 14) / 2, floor - height - 10, "20" if last else "0", 20, weight=600, color=MAGENTA if last else MUTED, middle=True)
    d.text(left, floor + 58, "old versions that could go, one pass after each commit", 19, color=MUTED)
    d.text(left, 40, "On top of each bar: how many the pass removed", 22, weight=600)
    d.text(left, 72, "minVersionsToExpire: 20", 20, color=MUTED)
    d.save(path)


def draw(out: Path) -> None:
    """Write deck 9's diagrams into `out`."""
    _holders(out / "09-holders.svg")
    _flow(out / "09-flow.svg")
    _rounds(out / "09-rounds.svg")
    _states(out / "09-states.svg")
    _grace(out / "09-grace.svg")
    _tick(out / "09-tick.svg")
    _derived(out / "09-derived.svg")
    _threshold(out / "09-threshold.svg")
