"""The diagrams of deck 7, `07-provenance-and-events.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


CATALOG = ("door-open", False)
FOLLOWER = ("workflow", True)


def _order(path: Path) -> None:
    steps(
        path,
        {"Your pipeline": FOLLOWER, "Catalog": CATALOG, "Postgres": ("database", True), "S3 store": ("archive", True)},
        (
            ("Your pipeline", "Catalog", "commit these rows to segments; they come from recordings, version 1"),
            ("Catalog", "Postgres", "writes down first: segments is made from recordings"),
            ("Catalog", "S3 store", "makes the new version of the table"),
            ("Catalog", "Postgres", "writes the commit's record and the event it owes, together or not at all"),
            ("Catalog", "Your pipeline", "“version 1”"),
        ),
    )


def _left_behind(path: Path) -> None:
    d = Diagram(1600, 340)
    d.tall(24, 67, 340, "One commit", "segments,\nversion 1", "git-commit-horizontal", strong=True)
    rows = (
        ("The record", "who, when, which run, which version", "file-text"),
        ("One link for each input", "segments from recordings", "git-merge"),
        ("The names", "what each table was last called", "tag"),
        ("The event it owes", "signed, and not sent yet", "send"),
    )
    d.group(560, 8, 1016, 324, "Rows in the catalog's own database", "database")
    for index, (title, sub, name) in enumerate(rows):
        d.card(592 + index % 2 * 484, 72 + index // 2 * 128, 460, title, sub, name)
    d.arrow([(364, 170), (560 - GAP, 170)], "one write", (458, 170))
    d.save(path)


def _graph(path: Path) -> None:
    d = Diagram(1600, 260)
    names = (("recordings", "2 steps up"), ("segments", "1 step up"), ("words", "you ask here"))
    for index, (title, sub) in enumerate(names):
        d.card(24 + index * 576, 80, 400, title, sub, "table-2", strong=index == 2)
        if index:
            d.arrow([(24 + index * 576 - 176, 128), (24 + index * 576 - GAP, 128)])
    d.pill((512, 100), "split-recordings")
    d.pill((1088, 100), "count-words")
    d.arrow([(1376, 176), (1376, 226), (224, 226), (224, 176 + GAP)], "upstream", (800, 226), dashed=True)
    d.arrow([(224, 80), (224, 34), (1376, 34), (1376, 80 - GAP)], "downstream", (800, 34), dashed=True)
    d.save(path)


def _hidden(path: Path) -> None:
    d = Diagram(1600, 420)
    for row, (label, name) in enumerate((("What Alice is told", "eye"), ("What Bob is told", "lock"))):
        y = 8 + row * 212
        d.group(24, y, 1552, 192, label, name)
        d.card(56, y + 68, 420, "recordings", "2 steps up" if row == 0 else "somewhere up", "table-2")
        d.card(1124, y + 68, 420, "words", "both may see it", "table-2", strong=True)
    d.card(590, 76, 420, "segments", "1 step up", "table-2")
    d.arrow([(476, 124), (590 - GAP, 124)])
    d.arrow([(1010, 124), (1124 - GAP, 124)])
    d.arrow([(476, 336), (1124 - GAP, 336)], "through something Bob may not see", (800, 336), dashed=True)
    d.save(path)


def _cursor(path: Path) -> None:
    steps(
        path,
        {"Your program": FOLLOWER, "Feed": ("rss", False), "Your own store": ("database", True)},
        (
            ("Your program", "Feed", "What came after 1?"),
            ("Feed", "Your program", "One event. The cursor is now 2."),
            ("Your program", "Your program", "Does the work."),
            ("Your program", "Your own store", "Writes down 2, and asks after 2 next time."),
        ),
    )


def _three_senders(path: Path) -> None:
    d = Diagram(1600, 380)
    senders = (
        ("The request itself", "right after its commit", "door-open"),
        ("The relay", "every 10 s: what the bus did not take", "refresh-cw"),
        ("The reconcile timer", "every 10 min: what a crash left out", "clock"),
    )
    for index, (title, sub, name) in enumerate(senders):
        y = 16 + index * 124
        d.card(24, y, 540, title, sub, name)
        d.arrow([(564, y + 48), (660, y + 48)], head=False)
    d.arrow([(660, 64), (660, 312)], head=False)
    d.arrow([(660, 188), (780 - GAP, 188)])
    d.tall(780, 85, 330, "The same id", "from the commit", "fingerprint", strong=True)
    d.arrow([(1110, 188), (1246 - GAP, 188)])
    d.tall(1246, 85, 330, "Your program", "does each id once", "workflow", outside=True)
    d.save(path)


def _reset(path: Path) -> None:
    steps(
        path,
        {"Your program": FOLLOWER, "Feed": ("rss", False), "Catalog": CATALOG},
        (
            ("Your program", "Feed", "What came after 2? (It has been away for two weeks.)"),
            ("Feed", "Your program", "“reset”: true. Events after 2 are gone; here are the oldest there are."),
            ("Your program", "Catalog", "Reads each table it follows as it is now, and starts its own copy over."),
            ("Your program", "Feed", "What do you still have? It asks from 0 and goes on as before."),
        ),
    )


def _visible(path: Path) -> None:
    d = Diagram(1600, 400)
    d.text(48, 34, "the event, and every table it names", 24, weight=600)
    d.text(1064, 34, "Bob, who may see recordings and words", 24, weight=600)
    cases = (
        ("Write to recordings", "names recordings", "Served", "Bob may see every table in it", True),
        ("Write to segments", "names recordings and segments", "Passed over", "segments is hidden from Bob", False),
        ("Write to words", "names segments and words", "Passed over", "it would tell Bob about segments", False),
    )
    for index, (title, sub, outcome, why, served) in enumerate(cases):
        y = 60 + index * 114
        d.card(24, y, 640, title, sub, "git-commit-horizontal")
        d.arrow([(664, y + 48), (1040 - GAP, y + 48)], "may Bob see them all?", (852, y + 48))
        d.card(1040, y, 536, outcome, why, "circle-check" if served else "ban", strong=served)
    d.save(path)


def _parent(path: Path) -> None:
    d = Diagram(1600, 470)
    d.group(24, 8, 1552, 200, "Your pipeline's run", "workflow", outside=True)
    d.card(480, 76, 640, "split-recordings", "run bd2c5f83…, an id you chose", "workflow", outside=True)
    d.group(24, 262, 1552, 200, "A run for each commit", "door-open")
    d.card(56, 330, 700, "create_table.research$silver$segments", "run cbc81be0…", "git-commit-horizontal", strong=True)
    d.card(844, 330, 700, "the next commit of the same run", "a run of its own, with the same parent", "git-commit-horizontal")
    d.arrow([(406, 330), (406, 235), (640, 235), (640, 172 + GAP)], "parent", (520, 235))
    d.arrow([(1194, 330), (1194, 235), (960, 235), (960, 172 + GAP)], "parent", (1080, 235))
    d.save(path)


def _internal(path: Path) -> None:
    d = Diagram(1600, 430)
    d.group(24, 8, 1040, 414, "Inside", "lock")
    d.card(56, 110, 400, "Catalog", "publishes, reads", "door-open")
    d.card(56, 292, 400, "Maintenance", "reads, publishes", "brush-cleaning")
    d.tall(660, 126, 340, "NATS JetStream", "the bus: streams\nthat keep events", "radio", strong=True)
    d.arrow([(456, 158), (560, 158), (560, 200), (660 - GAP, 200)])
    d.arrow([(456, 340), (560, 340), (560, 270), (660 - GAP, 270)])
    d.tall(1236, 24, 340, "Your program", "one web request\nwith its own token", "workflow", outside=True)
    d.arrow([(1236, 60), (256, 60), (256, 110 - GAP)], "the commit feed", (660, 60))
    d.card(1236, 292, 340, "A bus login", "not for clients", "ban", bad=True)
    d.save(path)


def _signed(path: Path) -> None:
    steps(
        path,
        {
            "Catalog": CATALOG,
            "The event": ("send", False),
            "Secret store": ("key-round", True),
            "Feed": ("rss", False),
            "A forger": ("user", True),
        },
        (
            ("Catalog", "The event", "Signs all of it with its private key, on behalf of dex~alice."),
            ("Secret store", "Secret store", "The matching public key lies there, for whoever checks."),
            ("Feed", "The event", "Checks the signature before it serves the event."),
            ("A forger", "The event", "Changes the author to dex~mallory, and puts it on the bus."),
            ("Feed", "Feed", "The signature no longer fits. The event is passed over and counted."),
        ),
    )


def _notifier(path: Path) -> None:
    d = Diagram(1600, 420)
    d.group(24, 8, 420, 404, "Sjöbod", "warehouse")
    d.card(48, 76, 372, "The feed", "what happened", "rss")
    d.card(48, 268, 372, "Catalog", "may Bob be told?", "door-open")
    d.group(560, 8, 1016, 404, "Yours", "server", outside=True)
    d.tall(604, 117, 360, "A notifier", "a program with\nrights of its own", "send", outside=True)
    d.tall(1172, 117, 360, "People", "by mail or chat,\nas you like", "users", outside=True)
    d.arrow([(420, 124), (510, 124), (510, 190), (604 - GAP, 190)])
    d.arrow([(604, 260), (510, 260), (510, 316), (420 + GAP, 316)])
    d.arrow([(964, 220), (1172 - GAP, 220)], "tells", (1066, 220))
    d.save(path)


def _graph_tool(path: Path) -> None:
    d = Diagram(1600, 420)
    d.tall(24, 16, 340, "The feed", "OpenLineage events,\nas they are", "rss", strong=True)
    d.group(500, 0, 1076, 412, "Yours", "server", outside=True)
    d.card(540, 71, 420, "A small follower", "asks, and passes on", "workflow", outside=True)
    d.card(540, 276, 420, "Your engines", "report columns and jobs", "server", outside=True)
    d.tall(1176, 97, 360, "Your lineage tool", "draws and searches\nthe whole graph", "waypoints", outside=True)
    d.arrow([(364, 119), (540 - GAP, 119)])
    d.arrow([(960, 119), (1068, 119), (1068, 170), (1176 - GAP, 170)])
    d.arrow([(960, 324), (1068, 324), (1068, 230), (1176 - GAP, 230)], dashed=True)
    d.save(path)


def _one_event(path: Path) -> None:
    steps(
        path,
        {
            "Alice": ("user", True),
            "Catalog": CATALOG,
            "S3 store": ("archive", True),
            "Postgres": ("database", True),
            "Bus": ("radio", True),
            "A follower": FOLLOWER,
        },
        (
            ("Alice", "Catalog", "Adds a row to recordings."),
            ("Catalog", "S3 store", "Makes version 2."),
            ("Catalog", "Postgres", "Writes the record and event 1c089904…, marked “owed”."),
            ("Catalog", "Bus", "Sends the event. The bus is away. Alice is answered all the same: version 2."),
            ("Catalog", "Bus", "The relay sends the same event when the bus is back, and marks it “sent”."),
            ("A follower", "Catalog", "Asks what came after 1, and gets 1c089904…: recordings, version 2."),
        ),
    )


def draw(out: Path) -> None:
    """Write every diagram of the deck into `out`."""
    _order(out / "07-order.svg")
    _left_behind(out / "07-left-behind.svg")
    _graph(out / "07-graph.svg")
    _hidden(out / "07-hidden.svg")
    _cursor(out / "07-cursor.svg")
    _three_senders(out / "07-three-senders.svg")
    _reset(out / "07-reset.svg")
    _visible(out / "07-visible.svg")
    _parent(out / "07-parent.svg")
    _internal(out / "07-internal.svg")
    _signed(out / "07-signed.svg")
    _notifier(out / "07-notifier.svg")
    _graph_tool(out / "07-graph-tool.svg")
    _one_event(out / "07-one-event.svg")
