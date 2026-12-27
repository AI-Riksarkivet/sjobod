"""The diagrams of deck 8, `08-how-a-table-ages.md`."""

from pathlib import Path

from svgkit import CARD_H, GAP, HAIR, INK, MAGENTA, MUTED, Diagram, steps


#: The capture of the week on the last slides: per day, the value after the day's 24 writes and the one at its end.
_WEEK = (
    ("Data files", ((25, 25), (49, 49), (73, 1), (25, 25), (49, 49), (73, 1), (25, 25))),
    ("Versions kept", ((26, 26), (50, 24), (48, 27), (51, 24), (48, 24), (48, 27), (51, 24))),
    ("Rows no index covers", ((2400, 2400), (4800, 4800), (7200, 0), (2400, 2400), (4800, 4800), (7200, 0), (2400, 2400))),
)
#: The bars of the first of each pair. The value above each bar carries what the light colour alone does not.
_BEFORE = "#c9bcc0"


def _leftovers(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 300, "A write", "one new\nversion", "git-commit-horizontal", strong=True)
    d.arrow([(324, 220), (420, 220)], head=False)
    d.arrow([(420, 64), (420, 376)], head=False)
    rows = (
        ("One more small file", "an append never fills up an old one", "more files to open", "files"),
        ("One more old version", "with every file it names", "old bytes stay", "clock"),
        ("Rows no index knows", "it covers what was there when built", "searched one by one", "list-checks"),
    )
    for index, (title, sub, cost, icon) in enumerate(rows):
        y = 16 + index * 156
        d.arrow([(420, y + 48), (500 - GAP, y + 48)])
        d.card(500, y, 560, title, sub, icon)
        d.arrow([(1060, y + 48), (1130 - GAP, y + 48)])
        d.card(1130, y, 446, cost, "", "circle-x", bad=True)
    d.save(path)


def _two_kinds(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(24, 12, 740, 476, "Sjöbod does it: deleting what nobody needs", "brush-cleaning")
    d.card(56, 72, 676, "Old versions", "once no policy, tag or live key keeps them", "clock", strong=True)
    d.card(56, 208, 676, "Files no version names", "left by a commit that never landed", "file-text", strong=True)
    d.card(56, 344, 676, "Dropped tables and branches", "after their deadline; a table's bytes only if switched on", "trash-2", strong=True)
    d.group(836, 12, 740, 312, "Your job does it: writing the table again", "workflow", outside=True)
    d.card(868, 72, 676, "Compaction", "many small files become a few large ones", "files", outside=True)
    d.card(868, 208, 676, "Index updates", "the new rows are added to each index", "list-checks", outside=True)
    d.card(868, 392, 676, "The list of what is due", "Sjöbod makes it, with the exact options", "send")
    d.arrow([(1206, 392), (1206, 324 + GAP)])
    d.save(path)


def _queue(path: Path) -> None:
    d = Diagram(1600, 440)
    for index, (title, sub) in enumerate(
        (("recordings", "written 40 times in a minute"), ("segments", "written once"), ("photos", "a day since its last pass"))
    ):
        d.card(24, 16 + index * 156, 440, title, sub, "table-2")
        d.arrow([(464, 64 + index * 156), (540, 64 + index * 156)], head=False)
    d.arrow([(540, 64), (540, 376)], head=False)
    d.arrow([(540, 220), (610 - GAP, 220)])
    d.tall(610, 117, 380, "The work queue", "one task for each table,\nhowever often it changed", "list-checks", strong=True)
    d.arrow([(990, 220), (1070, 220)], head=False)
    d.arrow([(1070, 126), (1070, 314)], head=False)
    for index, sub in enumerate(("takes one table", "takes another")):
        d.arrow([(1070, 126 + index * 188), (1150 - GAP, 126 + index * 188)])
        d.card(1150, 78 + index * 188, 426, f"Worker {index + 1}", sub, "brush-cleaning")
    d.save(path)


def _order(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 12, 1552, 196, "In the order of the list", "circle-check")
    d.group(24, 232, 1552, 196, "The other way round", "circle-x")
    for y, first, second, files, bad in ((72, "Index", "Compact", "1 file", False), (292, "Compact", "Index", "2 files", True)):
        d.card(56, y, 340, "40 small files", "32 of them indexed", "files")
        d.arrow([(396, y + 48), (456 - GAP, y + 48)])
        d.card(456, y, 300, first, "first", "list-checks" if first == "Index" else "layers")
        d.arrow([(756, y + 48), (816 - GAP, y + 48)])
        d.card(816, y, 300, second, "second", "list-checks" if second == "Index" else "layers")
        d.arrow([(1116, y + 48), (1176 - GAP, y + 48)])
        d.card(1176, y, 368, files, "the new rows apart" if bad else "every row in the index", "file-text", strong=not bad, bad=bad)
    d.save(path)


def _reclaim(path: Path) -> None:
    d = Diagram(1600, 470)
    versions = (("1", "9 days old", "goes"), ("2", "8 days old", "tag"), ("3", "8 days old", "goes"), ("4", "2 days old", "age"), ("5", "now", "newest"))
    w, step = 284, 317
    for index, (number, age, fate) in enumerate(versions):
        x = 24 + index * step
        goes = fate == "goes"
        d.card(x, 24, w, f"Version {number}", age, "git-commit-horizontal", strong=goes)
        if index:
            d.arrow([(x - step + w, 72), (x - GAP, 72)])
        d.arrow([(x + w / 2, 120), (x + w / 2, 200 - GAP)])
        title, sub, icon = {
            "goes": ("Removed", "with its own files", "trash-2"),
            "tag": ("Kept", "tag: reviewed", "tag"),
            "age": ("Kept", "under 7 days old", "clock"),
            "newest": ("Kept", "always kept", "circle-check"),
        }[fate]
        d.card(x, 200, w, title, sub, icon, strong=goes)
    d.card(24, 350, 1552, "The files only version 1 or 3 used go with them", "a file that version 2, 4 or 5 still names stays where it is", "files")
    d.save(path)


def _one_reclaimer(path: Path) -> None:
    d = Diagram(1600, 460)
    d.group(24, 12, 1552, 206, "Lance's own cleanup: runs in whichever program commits", "circle-x", outside=True)
    d.group(24, 242, 1552, 206, "Sjöbod: one place cleans", "circle-check")
    lances = (("Any writer", "with the setting on", "workflow"), ("Deletes old versions", "as part of its commit", "trash-2"))
    ours = (("Any writer", "the setting is refused", "workflow"), ("Only commits", "deletes nothing", "git-commit-horizontal"))
    for y, (first, second), third, bad in (
        (76, lances, ("Asks nobody", "no policy, no hold", "circle-x"), True),
        (306, ours, ("Maintenance", "reads the policy, then deletes", "brush-cleaning"), False),
    ):
        d.card(56, y, 440, *first, outside=True)
        d.arrow([(496, y + 48), (580 - GAP, y + 48)])
        d.card(580, y, 440, *second)
        d.arrow([(1020, y + 48), (1104 - GAP, y + 48)])
        d.card(1104, y, 440, *third, bad=bad, strong=not bad)
    d.save(path)


def _branch(path: Path) -> None:
    d = Diagram(1600, 420)
    d.tall(24, 107, 290, "Branch relabel", "somebody\ndeletes it", "git-branch")
    d.arrow([(314, 210), (400 - GAP, 210)])
    d.tall(400, 107, 330, "Hidden", "no reader can open it,\nits files are all there", "eye", strong=True)
    d.arrow([(730, 180), (820, 180), (820, 64), (900 - GAP, 64)])
    d.arrow([(730, 240), (820, 240), (820, 356), (900 - GAP, 356)])
    d.card(900, 16, 676, "Restored before the deadline", "the same branch, with every commit it had", "refresh-cw")
    d.card(900, 308, 676, "Destroyed after the deadline", "by a timer of the catalog, once an hour", "trash-2", bad=True)
    d.pill((1238, 210), "until then, the name cannot be used again")
    d.save(path)


def _clone(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 12, 700, 416, "The source: recordings", "table-2")
    d.card(56, 76, 636, "Version 41", "", "git-commit-horizontal")
    d.card(56, 192, 636, "Version 42", "kept by a tag that the catalog made", "tag", strong=True)
    d.card(56, 308, 636, "Version 43", "", "git-commit-horizontal")
    d.group(980, 12, 596, 416, "A shallow clone: my-experiment", "table-2")
    d.card(1012, 308, 532, "Its own changes", "in its own folder", "folder")
    d.card(1012, 192, 532, "No copy of the rest", "it reads the source's files", "files")
    d.arrow([(1012, 240), (692 + GAP, 240)], "reads", (852, 240))
    d.save(path)


def _orphans(path: Path) -> None:
    d = Diagram(1600, 460)
    d.group(24, 12, 620, 436, "Every file in the table's folder", "folder")
    d.card(56, 72, 556, "Named by a version", "that is still kept", "file-check")
    d.card(56, 192, 556, "Named by none, 3 days old", "a commit may still be running", "file-text")
    d.card(56, 312, 556, "Named by none, 9 days old", "nobody is coming back for it", "file-text", strong=True)
    fates = (
        ("Stays", "", "circle-check"),
        ("Stays for now", "looked at again", "clock"),
        ("Deleted", "by Lance's cleanup, or by a check for what it leaves", "trash-2"),
    )
    for index, (title, sub, icon) in enumerate(fates):
        y = 72 + index * 120
        d.arrow([(612, y + CARD_H / 2), (860 - GAP, y + CARD_H / 2)])
        d.card(860, y, 716, title, sub, icon, strong=index == 2)
    d.save(path)


def _overwritten(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 117, 300, "A commit", "adds a file\nto the table", "git-commit-horizontal")
    d.arrow([(324, 190), (380, 190), (380, 64), (440 - GAP, 64)])
    d.arrow([(324, 250), (380, 250), (380, 376), (440 - GAP, 376)])
    d.card(440, 16, 520, "The catalog's record", "the file's size and fingerprint, that day", "scroll-text")
    d.card(440, 328, 520, "The file in the store", "somebody with a key put another over it", "file-text", bad=True)
    d.arrow([(960, 64), (1020, 64), (1020, 190), (1080 - GAP, 190)])
    d.arrow([(960, 376), (1020, 376), (1020, 250), (1080 - GAP, 250)])
    d.tall(1080, 117, 496, "The next pass compares", "they differ: an error names the file,\nand an alert goes to a person", "git-compare", strong=True)
    d.save(path)


def _week(path: Path) -> None:
    d = Diagram(1600, 620)
    left, day, bar, height = 330, 178, 62, 108
    d.back.append(f'<rect x="{left}" y="8" width="22" height="22" rx="4" fill="{_BEFORE}"/>')
    d.text(left + 32, 26, "after the day's 24 writes", 21, color=MUTED)
    d.back.append(f'<rect x="{left + 330}" y="8" width="22" height="22" rx="4" fill="{MAGENTA}"/>')
    d.text(left + 362, 26, "at the end of the day", 21, color=MUTED)
    for panel, (title, days) in enumerate(_WEEK):
        base = 188 + panel * 172
        top = max(first for first, _ in days)
        d.text(24, base - 44, title, 26, weight=600, color=INK)
        d.back.append(f'<line x1="{left - 8}" y1="{base}" x2="1576" y2="{base}" stroke="{HAIR}" stroke-width="2"/>')
        for index, pair in enumerate(days):
            for side, (value, color) in enumerate(zip(pair, (_BEFORE, MAGENTA), strict=True)):
                x = left + index * day + side * (bar + 3)
                tall = value / top * height
                r = min(4.0, tall)
                corner, right = base - tall, x + bar
                shape = f"M{x},{base} V{corner + r} Q{x},{corner} {x + r},{corner} H{right - r} Q{right},{corner} {right},{corner + r} V{base} Z"
                d.back.append(f'<path d="{shape}" fill="{color}"/>')
                d.text(x + bar / 2, base - tall - 8, f"{value:,}".replace(",", " "), 20, weight=600 if side else 400, color=INK if side else MUTED, middle=True)
    for index in range(7):
        ran = index in (2, 5)
        d.text(left + index * day + bar, 566, f"day {index + 1}", 21, weight=600 if ran else 400, color=INK if ran else MUTED, middle=True)
        if ran:
            d.text(left + index * day + bar, 598, "your jobs run", 21, weight=600, color=MAGENTA, middle=True)
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _leftovers(out / "08-leftovers.svg")
    _two_kinds(out / "08-two-kinds.svg")
    _queue(out / "08-queue.svg")
    _order(out / "08-order.svg")
    _reclaim(out / "08-reclaim.svg")
    _one_reclaimer(out / "08-one-reclaimer.svg")
    _branch(out / "08-branch.svg")
    _clone(out / "08-clone.svg")
    _orphans(out / "08-orphans.svg")
    _overwritten(out / "08-overwritten.svg")
    _week(out / "08-week.svg")
    actors = {
        "Your program": ("workflow", True), "You": ("user", True), "Catalog": ("door-open", False), "Maintenance": ("brush-cleaning", False),
        "Event bus": ("radio", True), "S3 store": ("archive", True), "Work queue": ("list-checks", False),
    }  # fmt: skip
    steps(
        out / "08-starts.svg",
        actors,
        (
            ("Your program", "Catalog", "commits a write to recordings"),
            ("Catalog", "Event bus", "announces the commit"),
            ("Event bus", "Maintenance", "delivers it, and maintenance checks that the catalog signed it"),
            ("Maintenance", "Work queue", "puts recordings on the queue, held back for five minutes"),
            ("Work queue", "Maintenance", "hands the table to a free worker, once for all the writes in between"),
        ),
    )
    steps(
        out / "08-pass.svg",
        actors,
        (
            ("Maintenance", "Catalog", "asks for a key to this one table, if there is anything to clean"),
            ("Maintenance", "S3 store", "removes the old versions the policy lets go, on main and on each branch"),
            ("Maintenance", "S3 store", "removes what unfinished commits left behind"),
            ("Maintenance", "Maintenance", "writes down which jobs the table is due"),
            ("Maintenance", "S3 store", "checks that no committed file has been changed"),
            ("Maintenance", "Work queue", "sets the next visit: within a day, sooner if enough old versions are about to expire"),
        ),
    )
    steps(
        out / "08-trash.svg",
        actors,
        (
            ("You", "Catalog", "drop recordings; its name is free, and nobody can open the table"),
            ("Catalog", "Catalog", "keeps its files, versions and rights, with a deadline 7 days away"),
            ("You", "Catalog", "can undrop until then, and everything is back as it was"),
            ("Maintenance", "Catalog", "after the deadline, has every right on the table revoked; the drop is final"),
            ("Maintenance", "S3 store", "deletes the bytes in the daily scan, if your platform switched that on"),
        ),
    )
    steps(
        out / "08-no-key.svg",
        actors,
        (
            ("Maintenance", "Catalog", "shows the identity of its own pod, and asks for recordings"),
            ("Catalog", "Catalog", "checks its rights, and refuses if a policy keeps the whole history"),
            ("Catalog", "Maintenance", "answers a key for that table: read and delete, never write, 15 minutes"),
            ("Maintenance", "S3 store", "deletes with that key; the store refuses it anywhere else, and on any tag"),
        ),
    )
