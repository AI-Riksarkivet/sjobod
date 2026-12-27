"""The diagrams of deck 10, `10-the-catalogs-records.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


ACTORS = {
    "Alice": ("user", True), "Bob": ("user", True), "Catalog": ("door-open", False), "One catalog": ("door-open", False),
    "Another catalog": ("door-open", False), "The timer": ("clock", False), "New pods": ("door-open", False),
    "Migration job": ("workflow", False), "Postgres": ("database", True), "S3 store": ("archive", True),
    "Secret store": ("key-round", True), "Secret sync": ("refresh-cw", True),
}  # fmt: skip


def _two_truths(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 620, 424, "The S3 store", "archive", outside=True)
    d.card(56, 72, 556, "The rows", "every version, in Lance's files", "table-2", outside=True)
    d.card(56, 188, 556, "The commit", "which version is the newest", "git-commit-horizontal", outside=True)
    d.card(56, 304, 556, "The names", "a Lance table of its own", "folder-tree", outside=True)
    d.group(956, 8, 620, 424, "Postgres", "database", outside=True)
    d.card(988, 72, 556, "The place", "whose folder is whose", "warehouse")
    d.card(988, 188, 556, "The state", "protected, dropped, until when", "lock")
    d.card(988, 304, 556, "The promises", "contracts, policies, projects", "file-check")
    d.tall(676, 122, 248, "One id", "in both,\nfor each table", "fingerprint", strong=True)
    d.arrow([(676, 225), (644 + GAP, 225)])
    d.arrow([(924, 225), (956 - GAP, 225)])
    d.save(path)


def _one_row(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 380, "One row", "for the table\nsegments", "database", strong=True)
    d.arrow([(404, 220), (490, 220)], head=False)
    d.arrow([(490, 64), (490, 382)], head=False)
    fields = (
        ("What it is", "its id, its name and the folder that holds its files", "table-2"),
        ("Protected", "yes or no, and who said so", "lock"),
        ("In the trash", "dropped when, by whom, and until when it can come back", "trash-2"),
        ("Still owed", "a step that somebody has begun, who, and since when", "list-checks"),
    )
    for index, (title, sub, name) in enumerate(fields):
        d.arrow([(490, 64 + index * 106), (570 - GAP, 64 + index * 106)])
        d.card(570, 16 + index * 106, 1006, title, sub, name)
    d.save(path)


def _three_systems(path: Path) -> None:
    d = Diagram(1600, 480)
    d.card(560, 8, 480, "Drop segments", "one request", "trash-2", strong=True)
    d.arrow([(800, 104), (800, 160)], head=False)
    d.arrow([(260, 160), (1340, 160)], head=False)
    places = (
        ("Postgres", "the row says\nit is dropped", "database"),
        ("S3 store", "the name goes from\nthe list of names", "archive"),
        ("OpenFGA", "rights stay, in case\nit is taken back", "shield-check"),
    )
    for index, (title, sub, name) in enumerate(places):
        x = 60 + index * 540
        d.arrow([(x + 200, 160), (x + 200, 210 - GAP)])
        d.tall(x, 210, 400, title, sub, name, outside=True)
    d.pill((800, 450), "no transaction reaches across the three")
    d.save(path)


def _events_owed(path: Path) -> None:
    d = Diagram(1600, 400)
    d.group(24, 8, 620, 384, "One transaction", "database")
    d.card(56, 84, 556, "The table's row", "dropped, by Alice", "table-2")
    d.card(56, 256, 556, "The event's row", "table_dropped, owed", "rss", strong=True)
    d.arrow([(612, 304), (740 - GAP, 304)])
    d.card(740, 256, 400, "The relay", "sends what is owed", "send")
    d.arrow([(1140, 304), (1216 - GAP, 304)])
    d.card(1216, 256, 360, "NATS", "takes the event", "radio", outside=True)
    d.pill((334, 218), "both are marked, or neither is")
    d.save(path)


def _roles(path: Path) -> None:
    d = Diagram(1600, 510)
    d.group(24, 8, 1552, 252, "Roles that hold rights, and that nobody can log in as", "ban")
    roles = (
        ("Migrator", "owns the tables", "workflow", "The migration job", "for one run"),
        ("Catalog", "writes the records", "door-open", "The catalog's pods", "one for them all, for an hour"),
        ("Maintenance", "writes only its own", "brush-cleaning", "Maintenance's pods", "one for them all, for an hour"),
    )
    for index, (title, sub, name, who, how) in enumerate(roles):
        x = 60 + index * 510
        d.card(x, 72, 460, title, sub, name, strong=index == 1)
        d.arrow([(x + 230, 366), (x + 230, 168 + GAP)], "a login", (x + 230, 310))
        d.card(x, 366, 460, who, how, "key-round")
    d.save(path)


def _floor(path: Path) -> None:
    d = Diagram(1600, 400)
    d.tall(24, 97, 400, "The schema", "is at 0049, and serves\nimages from 0032 on", "database", strong=True)
    d.arrow([(424, 200), (500, 200)], head=False)
    d.arrow([(500, 72), (500, 328)], head=False)
    images = (
        ("An image that knows 0031", "too old", "Refuses to start", "it cannot read every row", "circle-x", True),
        ("An image that knows 0047", "older, and still right", "Runs", "so a rollout can overlap", "circle-check", False),
        ("An image that needs 0050", "newer than the schema", "Waits", "for the migration job", "clock", False),
    )
    for index, (title, sub, end, why, name, bad) in enumerate(images):
        y = 24 + index * 128
        d.arrow([(500, y + 48), (560 - GAP, y + 48)])
        d.card(560, y, 500, title, sub, "layers")
        d.arrow([(1060, y + 48), (1120 - GAP, y + 48)])
        d.card(1120, y, 456, end, why, name, bad=bad)
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _two_truths(out / "10-two-truths.svg")
    _one_row(out / "10-one-row.svg")
    _three_systems(out / "10-three-systems.svg")
    _events_owed(out / "10-events-owed.svg")
    _roles(out / "10-roles.svg")
    _floor(out / "10-floor.svg")
    steps(
        out / "10-check-then-write.svg",
        ACTORS,
        (
            ("Alice", "Catalog", "drops segments"),
            ("Catalog", "Postgres", "asks: is it protected? No"),
            ("Bob", "Catalog", "protects segments, and is told that it is done"),
            ("Catalog", "Postgres", "marks it dropped, on an answer that was true a moment ago"),
        ),
    )
    steps(
        out / "10-owed-step.svg",
        ACTORS,
        (
            ("Alice", "Catalog", "drops segments"),
            ("Catalog", "Postgres", "marks the row dropped, and writes down that a step is owed"),
            ("Catalog", "S3 store", "takes the name out of the list of names"),
            ("Catalog", "Postgres", "clears the owed step"),
            ("Catalog", "Alice", "answers that it is dropped"),
        ),
    )
    steps(
        out / "10-timer.svg",
        ACTORS,
        (
            ("The timer", "Postgres", "which steps have been owed for longer than any request takes?"),
            ("The timer", "S3 store", "does the name segments still lead to this table?"),
            ("The timer", "S3 store", "then takes it out; if it is gone already, there is nothing to do"),
            ("The timer", "Postgres", "clears the step, if it is still owed by the same drop"),
        ),
    )
    steps(
        out / "10-one-replica.svg",
        ACTORS,
        (
            ("One catalog", "Postgres", "takes the timer's lock, and marks this half minute as done by it"),
            ("Another catalog", "Postgres", "wants the same lock, does not get it, and sits this one out"),
            ("One catalog", "Postgres", "does the work, and keeps looking whether the lock is still its own"),
            ("One catalog", "Postgres", "dies: its connection closes, and the lock is free"),
            ("Another catalog", "Postgres", "takes the lock for the next half minute"),
        ),
    )
    steps(
        out / "10-login.svg",
        ACTORS,
        (
            ("Secret sync", "Secret store", "every 15 minutes, asks for a new login for the catalog"),
            ("Secret store", "Postgres", "creates one that works for an hour, with the catalog role's rights"),
            ("Secret sync", "Catalog", "puts name and password in a file that the pod can see"),
            ("Catalog", "Postgres", "opens its next connections with it, and lets the older ones go"),
            ("Secret store", "Postgres", "removes the old login when its hour is over"),
        ),
    )
    steps(
        out / "10-migrations.svg",
        ACTORS,
        (
            ("Migration job", "Secret store", "gets a login for this one run"),
            ("Migration job", "Postgres", "takes a lock, so that only one migration runs"),
            ("Migration job", "Postgres", "makes every missing change in one transaction: all of them, or none"),
            ("New pods", "Postgres", "wait until the schema is new enough, and then start"),
        ),
    )
