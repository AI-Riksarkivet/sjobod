"""The diagrams of deck 5, `05-a-write-end-to-end.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


ACTORS = {
    "Your program": ("workflow", True), "Another program": ("workflow", True), "Catalog": ("door-open", False),
    "The timer": ("clock", False), "OpenFGA": ("shield-check", True), "S3 store": ("archive", True),
    "Postgres": ("database", True), "NATS": ("radio", True),
}  # fmt: skip


def _path(path: Path) -> None:
    d = Diagram(1600, 500)
    w = 264
    xs = [48 + index * (w + 46) for index in range(5)]
    d.group(24, 8, 2 * w + 88, 484, "May still be refused", "scale")
    d.group(xs[2] - 16, 8, w + 32, 484, "Counts", "git-commit-horizontal")
    d.group(xs[3] - 18, 8, 2 * w + 88, 484, "Is followed up", "refresh-cw")
    stages = (
        ("Judge", "who, and by\nwhich rules", "shield-check"),
        ("Write", "new files that\nnobody reads yet", "files"),
        ("Commit", "one small file,\ncreated once", "git-commit-horizontal"),
        ("Record", "the run, and the\nevent it owes", "scroll-text"),
        ("Announce", "one event for\nthe version", "rss"),
    )
    places = (("OpenFGA", "shield-check"), ("S3 store", "archive"), ("S3 store", "archive"), ("Postgres", "database"), ("NATS", "radio"))
    for index, ((title, sub, name), (place, icon)) in enumerate(zip(stages, places, strict=True)):
        d.tall(xs[index], 72, w, title, sub, name, strong=index == 2)
        d.card(xs[index], 372, w, place, "", icon, outside=True)
        d.arrow([(xs[index] + w / 2, 278), (xs[index] + w / 2, 372 - GAP)])
        if index:
            d.arrow([(xs[index] - 46, 175), (xs[index] - GAP, 175)])
    d.save(path)


def _the_gap(path: Path) -> None:
    d = Diagram(1600, 486)
    lanes = (
        (
            "Commit first, then tell",
            ("The commit lands", "version 2 is there", "git-commit-horizontal"),
            ("The process dies", "between the two", "circle-x"),
            ("Nobody is told", "of a real version", "circle-x"),
        ),
        (
            "Tell first, then commit",
            ("The event is sent", "it says version 2 is there", "rss"),
            ("The process dies", "between the two", "circle-x"),
            ("Everybody is told", "of no version at all", "circle-x"),
        ),
    )
    for lane, (label, *cards) in enumerate(lanes):
        y = 8 + lane * 244
        d.group(24, y, 1552, 226, label, "git-commit-horizontal" if lane == 0 else "rss", outside=True)
        for index, (title, sub, name) in enumerate(cards):
            x = 60 + index * 510
            d.card(x, y + 84, 440, title, sub, name, bad=index > 0)
            if index:
                d.arrow([(x - 70, y + 132), (x - GAP, y + 132)])
    d.save(path)


def _one_id(path: Path) -> None:
    d = Diagram(1600, 440)
    facts = (
        ("The table's id", "not its name", "table-2"),
        ("The branch", "main, or another", "git-branch"),
        ("The version", "2", "layers"),
        ("The commit's own id", "chosen by Lance", "fingerprint"),
    )
    for index, (title, sub, name) in enumerate(facts):
        d.card(24, 16 + index * 106, 440, title, sub, name)
        d.arrow([(464, 64 + index * 106), (560, 64 + index * 106)], head=False)
    d.arrow([(560, 64), (560, 382)], head=False)
    d.arrow([(560, 223), (650 - GAP, 223)])
    d.tall(650, 120, 320, "One event id", "mixed with a key\nonly we hold", "key-round", strong=True)
    d.arrow([(970, 223), (1050, 223)], head=False)
    d.arrow([(1050, 117), (1050, 329)], head=False)
    d.arrow([(1050, 117), (1130 - GAP, 117)])
    d.arrow([(1050, 329), (1130 - GAP, 329)])
    d.card(1130, 69, 446, "Sent by the request", "33dc8784-5d46-…", "send")
    d.card(1130, 281, 446, "Sent again by a timer", "33dc8784-5d46-…", "clock")
    d.save(path)


def _the_fence(path: Path) -> None:
    d = Diagram(1600, 430)
    d.card(24, 60, 470, "Maintenance", "deletes old versions", "brush-cleaning")
    d.card(24, 274, 470, "Your program", "puts a tag on one of them", "tag", outside=True)
    d.tall(640, 104, 360, "The table's history", "held by one kind\nof work at a time", "lock", strong=True)
    d.arrow([(494, 108), (567, 108), (567, 175), (640 - GAP, 175)])
    d.arrow([(494, 322), (567, 322), (567, 240), (640 - GAP, 240)])
    d.arrow([(1000, 175), (1073, 175), (1073, 108), (1146 - GAP, 108)])
    d.arrow([(1000, 240), (1073, 240), (1073, 322), (1146 - GAP, 322)])
    d.card(1146, 60, 430, "First to ask", "goes on", "circle-check")
    d.card(1146, 274, 430, "The other", "409: try again shortly", "refresh-cw")
    d.save(path)


def _the_files(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 730, 424, "At the commit", "git-commit-horizontal")
    d.card(56, 84, 666, "data/0100010100….lance", "the file, in the S3 store", "file-text", outside=True)
    d.card(56, 292, 666, "A row in Postgres", "its path, its 698 bytes, its fingerprint", "database", strong=True)
    d.arrow([(389, 180), (389, 292 - GAP)], "remembered", (389, 233))
    d.group(846, 8, 730, 424, "At each later look", "brush-cleaning")
    d.card(878, 84, 666, "Still the same", "nothing to do", "circle-check")
    d.card(878, 292, 666, "Something else is there", "an alert, and the log names the file", "circle-x", bad=True)
    d.arrow([(722, 340), (800, 340), (800, 132), (878 - GAP, 132)])
    d.arrow([(800, 340), (878 - GAP, 340)])
    d.save(path)


def _kill_it(path: Path) -> None:
    d = Diagram(1600, 520)
    w = 264
    xs = [48 + index * (w + 46) for index in range(5)]
    d.group(24, 8, 1552, 268, "The process dies right after it has …", "circle-x", outside=True)
    d.group(24, 296, 1552, 216, "Then", "refresh-cw")
    stages = (
        ("judged", "nothing written", "shield-check"),
        ("written files", "no version yet", "files"),
        ("committed", "no row yet", "git-commit-horizontal"),
        ("recorded", "event not sent", "scroll-text"),
        ("announced", "not marked sent", "rss"),
    )
    ends = (
        ("Nothing", "ask again"),
        ("Stray files", "removed later"),
        ("Found", "then announced"),
        ("Sent", "by the relay"),
        ("Sent twice", "under one id"),
    )
    for index, ((title, sub, name), (end, how)) in enumerate(zip(stages, ends, strict=True)):
        d.tall(xs[index], 66, w, title, sub, name, strong=index == 2)
        d.arrow([(xs[index] + w / 2, 242), (xs[index] + w / 2, 366 - GAP)])
        d.card(xs[index], 366, w, end, how, ("ban", "brush-cleaning", "clock", "send", "copy")[index])
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _path(out / "05-path.svg")
    _the_gap(out / "05-gap.svg")
    _one_id(out / "05-one-id.svg")
    _the_fence(out / "05-fence.svg")
    _the_files(out / "05-files.svg")
    _kill_it(out / "05-kill.svg")
    steps(
        out / "05-judge.svg",
        ACTORS,
        (
            ("Catalog", "OpenFGA", "may dex~alice write data to this table? A no ends it here: 403"),
            ("Catalog", "Postgres", "does the warehouse take writes, or did somebody turn it off?"),
            ("Catalog", "S3 store", "does a namespace above the table demand a run? Then is there one?"),
            ("Catalog", "OpenFGA", "may dex~alice read each table that the run names as an input?"),
            ("Catalog", "Catalog", "writes the decision to the audit log, whichever way it went"),
        ),
    )
    steps(
        out / "05-outbox.svg",
        ACTORS,
        (
            ("Catalog", "Postgres", "files: a commit to this table is coming, and who makes it"),
            ("Catalog", "S3 store", "commits the version, with its run inside. Then the process dies"),
            ("The timer", "S3 store", "reads the versions of every table that was filed"),
            ("The timer", "Postgres", "finds a version that nobody recorded, and records it"),
            ("The timer", "NATS", "sends the event that the dead process would have sent"),
        ),
    )
    steps(
        out / "05-filed.svg",
        ACTORS,
        (
            ("Catalog", "Postgres", "files the event as intended, with how to tell whether the change happened"),
            ("Catalog", "OpenFGA", "makes the change: Bob may now read recordings"),
            ("Catalog", "Postgres", "marks the event owed"),
            ("Catalog", "NATS", "sends it, and marks it sent"),
            ("The timer", "OpenFGA", "for one left as intended: did it happen? Then send it, else delete it"),
        ),
    )
    steps(
        out / "05-turn.svg",
        ACTORS,
        (
            ("Your program", "Catalog", "renames a column: the commit was planned on version 7"),
            ("Another program", "Catalog", "appends in a tight loop, and has made version 8 meanwhile"),
            ("Catalog", "Postgres", "the rename lost the race, so it takes the table's next turn"),
            ("Another program", "Catalog", "appends again, and waits while somebody holds the turn"),
            ("Your program", "Catalog", "is planned again on version 8, and lands as version 9"),
        ),
    )
