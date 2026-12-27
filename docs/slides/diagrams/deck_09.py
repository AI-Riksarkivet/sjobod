"""The diagrams of deck 9, `09-erasing-a-person.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, MAGENTA, MUTED, PANEL, Diagram, steps


#: The captured erasure, step by step: what was done, the files of recordings and of segments that still held the name,
#: and what the obligations said.
_FOLLOWED = (
    ("Before anybody asks", 4, 1, ""),
    ("Alice records the obligation", 4, 1, "open"),
    ("The job deletes the rows on main", 4, 1, "open: not rewritten yet"),
    ("It rewrites main and the branch; Bob verifies", 0, 1, "open: segments is owed"),
    ("Alice records one on segments; Bob verifies", 0, 1, "recordings released"),
    ("The job does segments; Bob verifies", 0, 0, "segments released"),
)


def _delete_me(path: Path) -> None:
    d = Diagram(1600, 420)
    d.tall(24, 107, 320, "Delete me", "one person's\nrequest", "user", outside=True)
    d.arrow([(344, 210), (440, 210)], head=False)
    d.arrow([(440, 64), (440, 356)], head=False)
    for index, (title, sub, icon) in enumerate(
        (
            ("Version 1", "the recording is in it", "git-commit-horizontal"),
            ("Version 2", "the recording is still in it", "git-commit-horizontal"),
            ("Version 3", "the rows are gone from this one", "git-commit-horizontal"),
        )
    ):
        y = 16 + index * 146
        d.arrow([(440, y + 48), (520 - GAP, y + 48)])
        d.card(520, y, 500, title, sub, icon, strong=index == 2)
        d.arrow([(1020, y + 48), (1100 - GAP, y + 48)])
        d.card(1100, y, 476, "Its files stay as they were", "no file is ever changed", "files", bad=index < 2)
    d.save(path)


def _where(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(24, 12, 1080, 476, "In the table itself: recordings", "table-2")
    cards = (
        ("The newest version", "on main", "git-commit-horizontal"), ("Every older version", "until it is removed", "clock"),
        ("Every branch", "somebody's own copy", "git-branch"), ("What a tag keeps", "for as long as it is there", "tag"),
        ("An index", "it holds the names itself", "list-checks"), ("A deleted row", "marked, not taken away", "eye"),
    )  # fmt: skip
    for index, (title, sub, icon) in enumerate(cards):
        d.card(56 + (index % 2) * 516, 72 + (index // 2) * 136, 500, title, sub, icon)
    d.group(1180, 12, 396, 476, "In another table", "git-merge")
    d.tall(1212, 130, 332, "segments", "a job made it\nfrom recordings", "table-2", strong=True)
    d.arrow([(1104, 233), (1212 - GAP, 233)])
    d.save(path)


def _clock(path: Path) -> None:
    d = Diagram(1600, 400)
    d.arrow([(60, 62), (1560, 62)])
    for x, label in ((186, "day 0"), (800, "until day 30"), (1414, "day 30")):
        d.pill((x, 62), label)
    d.tall(24, 130, 324, "Recorded", "the deadline is written\ndown with it", "scroll-text")
    d.tall(560, 130, 480, "Your job, then the check", "as often as it takes; each answer says\nwhat is still owed", "refresh-cw", strong=True)
    d.tall(1252, 130, 324, "Overdue", "shown in the list;\nnothing else happens", "clock", bad=True)
    d.save(path)


def _bytes(path: Path) -> None:
    d = Diagram(1600, 440)
    rows = (
        ("Rows you can see", "read, without using an index", "eye"),
        ("Rows a delete has hidden", "their bytes are still in the file", "file-text"),
        ("Indexes", "one built since the request proves nothing", "list-checks"),
    )
    for index, (title, sub, icon) in enumerate(rows):
        d.card(24, 16 + index * 156, 560, title, sub, icon)
        d.arrow([(584, 64 + index * 156), (634, 64 + index * 156)], head=False)
    d.arrow([(634, 64), (634, 376)], head=False)
    d.arrow([(634, 220), (700 - GAP, 220)])
    d.tall(700, 117, 340, "The catalog looks", "in every kept version,\nof main and each branch", "door-open", strong=True)
    d.arrow([(1040, 220), (1090, 220)], head=False)
    d.arrow([(1090, 64), (1090, 376)], head=False)
    for index, (title, sub, icon) in enumerate(
        (
            ("Nothing left", "released", "circle-check"),
            ("Old versions under a tag", "released, and the tag is named", "tag"),
            ("Anything else left", "stays open, and is named", "circle-x"),
        )
    ):
        d.arrow([(1090, 64 + index * 156), (1140 - GAP, 64 + index * 156)])
        d.card(1140, 16 + index * 156, 436, title, sub, icon, bad=index == 2)
    d.save(path)


def _made_from(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 330, "recordings", "the obligation\nis on this table", "table-2", strong=True)
    d.arrow([(354, 220), (640 - GAP, 220)], "its job named its input", (497, 160))
    d.tall(640, 117, 330, "segments", "known, and\nmust follow", "table-2")
    d.arrow([(970, 220), (1246 - GAP, 220)], "and so on", (1108, 160))
    d.tall(1246, 117, 330, "summaries", "known, and\nmust follow", "table-2")
    d.pill((800, 390), "a table whose job named no input is not known, and is not covered")
    d.save(path)


def _proof(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 330, "One erasure", "asked for, done,\nand checked", "circle-check", strong=True)
    d.arrow([(354, 220), (440, 220)], head=False)
    d.arrow([(440, 64), (440, 376)], head=False)
    for index, (title, sub, icon) in enumerate(
        (
            ("The obligation", "who asked and when, when it was released, and any tag that was in the way", "scroll-text"),
            ("The audit trail", "one line when it was recorded, one for each branch, one for each check", "activity"),
            ("The events", "a commit for each thing the job did, and a notice for each tag released", "rss"),
        )
    ):
        d.arrow([(440, 64 + index * 156), (520 - GAP, 64 + index * 156)])
        d.card(520, 16 + index * 156, 1056, title, sub, icon)
    d.save(path)


def _followed(path: Path) -> None:
    d = Diagram(1600, 600)
    lefts = (92, 780, 1020, 1230)
    for x, title in zip(lefts, ("", "in recordings", "in segments", "the obligations say"), strict=True):
        d.text(x, 34, title, 21, weight=600, color=MUTED)
    for index, (what, first, second, state) in enumerate(_FOLLOWED):
        y = 52 + index * 90
        if index % 2 == 0:
            d.back.append(f'<rect x="24" y="{y}" width="1552" height="90" rx="14" fill="{PANEL}"/>')
        if index:
            d.back.append(f'<circle cx="58" cy="{y + 45}" r="17" fill="{MAGENTA}"/>')
            d.text(58, y + 52, str(index), 18, weight=600, color="#ffffff", middle=True)
        d.text(lefts[0], y + 53, what, 24, weight=600, color=INK)
        for x, count, of in ((lefts[1], first, 4), (lefts[2], second, 1)):
            for spot in range(of):
                fill, border = (MAGENTA, MAGENTA) if spot < count else ("#ffffff", HAIR)
                place = f'x="{x + spot * 38}" y="{y + 30}" width="30" height="30" rx="4"'
                d.back.append(f'<rect {place} fill="{fill}" stroke="{border}" stroke-width="2"/>')
        d.text(lefts[3], y + 53, state, 23, color=INK)
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _delete_me(out / "09-delete-me.svg")
    _where(out / "09-where.svg")
    _clock(out / "09-clock.svg")
    _bytes(out / "09-bytes.svg")
    _made_from(out / "09-made-from.svg")
    _proof(out / "09-proof.svg")
    _followed(out / "09-followed.svg")
    actors = {
        "Alice": ("user", True), "Your job": ("workflow", True), "Catalog": ("door-open", False),
        "S3 store": ("archive", True),
    }  # fmt: skip
    steps(
        out / "09-verifies.svg",
        actors,
        (
            ("Alice", "Catalog", "asks for the rows of one person to be erased"),
            ("Catalog", "Catalog", "writes down the obligation, and deletes no row"),
            ("Your job", "Catalog", "deletes the rows, drops the indexes and rewrites the files that held them, on main and on each branch"),
            ("Your job", "Catalog", "says it is done, and sends the same condition again"),
            ("Catalog", "S3 store", "removes the old versions nothing holds, then reads what is left"),
            ("Catalog", "Your job", "answers released, or the list of what is still owed"),
        ),
    )
    steps(
        out / "09-follows.svg",
        actors,
        (
            ("Your job", "Catalog", "has finished recordings, and asks for the check"),
            ("Catalog", "Your job", "answers: segments was made from it, and nobody has asked for anything there"),
            ("Alice", "Catalog", "records an obligation on segments that follows the first"),
            ("Your job", "Catalog", "asks again; the one on recordings is released"),
            ("Your job", "Catalog", "rewrites segments and asks for its own check, to release the second"),
        ),
    )
    steps(
        out / "09-tag.svg",
        actors,
        (
            ("Your job", "Catalog", "has cleaned main and every branch"),
            ("Catalog", "S3 store", "finds the bytes in version 2 alone, which the tag reviewed keeps"),
            ("Catalog", "Alice", "releases the obligation, and tells Alice and each owner that the tag goes in seven days"),
            ("Catalog", "S3 store", "deletes the tag seven days later"),
            ("Alice", "Catalog", "asks for the old versions to be removed; version 2 goes, and the bytes with it"),
        ),
    )
