"""The diagrams of deck 1, `01-a-governed-lakehouse.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


def _a_folder(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(24, 16, 620, 468, "A bucket", "folder", outside=True)
    for index, (name, sub) in enumerate((("recordings/", "4 000 files"), ("recordings_v2/", "some of the same"), ("recordings_final/", "used by two teams"))):
        d.card(56, 84 + index * 128, 556, name, sub, "files", outside=True)
    questions = (
        ("Who wrote this?", "and may I ask them"),
        ("What was it made from?", "and with which job"),
        ("May I read it?", "says who"),
        ("Is it whole?", "or still being written"),
    )
    for index, (title, sub) in enumerate(questions):
        d.card(880, 16 + index * 124, 696, title, sub, "circle-help", bad=True)
    for index in range(3):
        d.arrow([(612, 132 + index * 128), (760, 132 + index * 128)], head=False)
    d.arrow([(760, 64), (760, 436)], head=False)
    for index in range(4):
        d.arrow([(760, 64 + index * 124), (880 - GAP, 64 + index * 124)])
    d.save(path)


def _what_it_is(path: Path) -> None:
    d = Diagram(1600, 430)
    d.group(24, 16, 460, 398, "Yours: any compute", "server", outside=True)
    d.card(48, 76, 412, "Pipelines", "any scheduler", "workflow", outside=True)
    d.card(48, 188, 412, "Notebooks", "pylance, lancedb", "book-open", outside=True)
    d.card(48, 300, 412, "People", "through the console", "users", outside=True)
    d.group(620, 16, 400, 398, "Sjöbod", "warehouse")
    d.tall(660, 112, 320, "The catalog", "decides, records\nand announces", "door-open", strong=True)
    d.group(1156, 16, 420, 398, "Yours: any S3 store", "database", outside=True)
    d.card(1180, 76, 372, "recordings", "sound", "music", outside=True)
    d.card(1180, 188, 372, "photos", "pictures", "image", outside=True)
    d.card(1180, 300, 372, "embeddings", "vectors", "waypoints", outside=True)
    d.arrow([(484, 215), (660 - GAP, 215)], "ask", (552, 215))
    d.arrow([(980, 215), (1156 - GAP, 215)], "keep", (1088, 215))
    d.save(path)


def _any_modality(path: Path) -> None:
    d = Diagram(1600, 440)
    inputs = (
        ("Sound", "a column of clips", "music"),
        ("Pictures", "a column of images", "image"),
        ("Text", "a column of strings", "type"),
        ("Vectors", "a column of numbers", "waypoints"),
    )
    for index, (title, sub, name) in enumerate(inputs):
        d.card(24, 16 + index * 106, 440, title, sub, name)
        d.arrow([(464, 64 + index * 106), (560, 64 + index * 106)], head=False)
    d.arrow([(560, 64), (560, 382)], head=False)
    d.arrow([(560, 223), (640 - GAP, 223)])
    d.tall(640, 120, 300, "A Lance table", "governed as\nany other", "table-2", strong=True)
    d.arrow([(940, 223), (1040, 223)], head=False)
    d.arrow([(1040, 64), (1040, 382)], head=False)
    for index, (title, sub, name) in enumerate(
        (
            ("The same checks", "who, and by which rule", "shield-check"),
            ("The same history", "every version, by whom", "clock"),
            ("The same lineage", "from which tables", "git-merge"),
            ("The same upkeep", "old versions, trash", "brush-cleaning"),
        )
    ):
        d.arrow([(1040, 64 + index * 106), (1116 - GAP, 64 + index * 106)])
        d.card(1116, 16 + index * 106, 460, title, sub, name)
    d.save(path)


def _architecture(path: Path) -> None:
    d = Diagram(1600, 600)
    w = 352
    xs = [48 + index * (w + 32) for index in range(4)]
    middles = [x + w / 2 for x in xs]
    d.group(24, 8, 1552, 164, "Who asks", "users", outside=True)
    d.card(xs[0], 60, w, "A person", "in a browser", "user", outside=True)
    d.card(xs[1], 60, w, "Your pipeline", "on your compute", "workflow", outside=True)
    d.card(xs[2], 60, w, "Files in git", "what should exist", "git-branch", outside=True)
    d.group(24, 212, 1552, 164, "Sjöbod", "warehouse")
    d.card(xs[0], 264, w, "Console", "the website", "layout-dashboard")
    d.card(xs[1], 264, w, "Catalog", "checks every request", "door-open", strong=True)
    d.card(xs[2], 264, w, "Operator", "keeps what git says", "refresh-cw")
    d.card(xs[3], 264, w, "Maintenance", "cleans up", "brush-cleaning")
    for index in range(3):
        d.arrow([(middles[index], 156), (middles[index], 264 - GAP)])
    d.arrow([(xs[0] + w, 312), (xs[1] - GAP, 312)])
    d.arrow([(xs[2], 312), (xs[1] + w + GAP, 312)])
    d.arrow([(middles[3], 360), (middles[3], 400), (middles[1] + 90, 400), (middles[1] + 90, 360 + GAP)], "its doors too", (1100, 400))
    d.group(24, 432, 1552, 164, "What your platform already runs", "server", outside=True)
    small = (1552 - 48 - 4 * 24) / 5
    for index, (title, sub, name) in enumerate(
        (
            ("Sign-in", "who is this", "fingerprint"),
            ("OpenFGA", "may they", "shield-check"),
            ("Postgres", "the records", "database"),
            ("S3 store", "the files", "archive"),
            ("NATS", "the events", "radio"),
        )
    ):
        d.card(48 + index * (small + 24), 484, small, title, sub, name, outside=True)
    d.arrow([(middles[1] - 60, 360), (middles[1] - 60, 484 - GAP)])
    d.save(path)


def _the_door(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 300, "Your pipeline", "a stock\nLance client", "workflow", outside=True)
    d.tall(650, 8, 300, "Catalog", "decides", "door-open", strong=True)
    d.tall(1276, 117, 300, "S3 store", "the table's\nfiles", "archive", outside=True)
    d.arrow([(324, 190), (440, 190), (440, 80), (650 - GAP, 80)], "may I? commit this", (487, 134))
    d.arrow([(950, 80), (1160, 80), (1160, 190), (1276 - GAP, 190)], "the new version", (1113, 134))
    d.arrow(
        [(324, 290), (440, 290), (440, 370), (1160, 370), (1160, 290), (1276 - GAP, 290)],
        "rows, pictures, sound: straight to the store, with a key that expires",
        (800, 370),
        dashed=True,
    )
    d.save(path)


def _names(path: Path) -> None:
    d = Diagram(1600, 300)
    d.row(
        12,
        (
            ("Project", "people and rules\nresearch", "building-2"),
            ("Warehouse", "one bucket\nresearch", "warehouse"),
            ("Namespace", "a folder\nbronze", "folder"),
            ("Table", "one Lance table\nrecordings", "table-2"),
        ),
        strong=3,
        gap=56,
    )
    d.pill((800, 262), "written research$bronze$recordings: the warehouse comes first, the project is not in the name")
    d.save(path)


def _feed(path: Path) -> None:
    d = Diagram(1600, 236)
    d.row(
        12,
        (
            ("A commit", "on recordings,\nversion 2", "git-commit-horizontal"),
            ("The feed", "one event for\neach commit", "rss"),
            ("Your pipeline", "asks what is new\nsince last time", "workflow"),
            ("Its next table", "segments, made\nfrom version 2", "table-2"),
        ),
        strong=1,
    )
    d.save(path)


def _maintenance(path: Path) -> None:
    d = Diagram(1600, 480)
    d.card(24, 167, 330, "A commit", "of any client", "git-commit-horizontal", outside=True)
    d.card(440, 167, 360, "Maintenance", "looks at the table", "brush-cleaning", strong=True)
    d.arrow([(354, 215), (440 - GAP, 215)])
    d.group(940, 8, 636, 270, "Does itself", "circle-check")
    d.card(964, 60, 588, "Old versions", "removed when no policy or tag keeps them", "clock")
    d.card(964, 168, 588, "The trash", "emptied after its deadline", "trash-2")
    d.group(940, 302, 636, 170, "Your job does", "workflow", outside=True)
    d.card(964, 354, 588, "Compaction and indexes", "listed as due, with the exact options", "list-checks", outside=True)
    d.arrow([(800, 200), (870, 200), (870, 143), (940 - GAP, 143)])
    d.arrow([(800, 230), (870, 230), (870, 387), (940 - GAP, 387)])
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _a_folder(out / "01-folder.svg")
    _what_it_is(out / "01-what.svg")
    _any_modality(out / "01-modality.svg")
    _architecture(out / "01-architecture.svg")
    _the_door(out / "01-door.svg")
    _names(out / "01-names.svg")
    _feed(out / "01-feed.svg")
    _maintenance(out / "01-maintenance.svg")
    actors = {
        "You": ("user", True), "Your program": ("workflow", True), "Sign-in": ("fingerprint", True), "Catalog": ("door-open", False),
        "OpenFGA": ("shield-check", True), "S3 store": ("archive", True), "Postgres": ("database", True),
    }  # fmt: skip
    steps(
        out / "01-sign-in.svg",
        actors,
        (
            ("Your program", "Sign-in", "shows who it is: a person's password, or a pod's own identity"),
            ("Sign-in", "Your program", "answers a signed token that soon expires"),
            ("Your program", "Catalog", "sends the token with every request"),
            ("Catalog", "Catalog", "checks the signature against the sign-in service's published keys"),
            ("Catalog", "OpenFGA", "asks whether dex~alice may do this to this table"),
        ),
    )
    steps(
        out / "01-credential.svg",
        actors,
        (
            ("Your program", "Catalog", "opens research$bronze$recordings"),
            ("Catalog", "OpenFGA", "may this caller read it, and may it write?"),
            ("Catalog", "S3 store", "exchanges its own pod's token for a session that reaches this one table"),
            ("Catalog", "Your program", "hands the session over; it ends after 15 minutes"),
            ("Your program", "S3 store", "reads and writes the table's files directly"),
        ),
    )
    steps(
        out / "01-follow.svg",
        actors,
        (
            ("You", "Catalog", "create recordings with two rows: version 1. Add a third: version 2"),
            ("Catalog", "Postgres", "files who, when and which version, with the event it owes"),
            ("Your program", "Catalog", "reads the feed: recordings is at version 2"),
            ("Your program", "S3 store", "reads version 2 and cuts it into segments"),
            ("Your program", "Catalog", "writes segments and names no run: refused, 400"),
            ("Your program", "Catalog", "writes it again, naming the run split-recordings and its input: version 1"),
            ("You", "Catalog", "ask what segments was made from: recordings, version 2, by split-recordings"),
        ),
    )
