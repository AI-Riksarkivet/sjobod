"""The diagrams of deck 12, `12-when-things-break.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


def _ways(path: Path) -> None:
    d = Diagram(1600, 480)
    columns = (
        (
            "Stops at once",
            "ban",
            (
                ("S3 store", "no files to read or write", "archive"),
                ("OpenFGA", "nobody can be checked", "shield-check"),
                ("Postgres", "no record, no commit", "database"),
            ),
        ),
        ("Goes on for a while", "clock", (("Sign-in", "until your token ends", "fingerprint"), ("Secret store", "while its login lasts", "key-round"))),
        ("Goes on", "circle-check", (("The bus", "announcements wait", "radio"), ("Telemetry", "records may be lost", "activity"))),
    )
    for column, (label, icon, cards) in enumerate(columns):
        x = 24 + column * 526
        d.group(x, 8, 500, 460, label, icon)
        for index, (title, sub, name) in enumerate(cards):
            d.card(x + 24, 76 + index * 124, 452, title, sub, name, outside=True)
    d.save(path)


def _openfga(path: Path) -> None:
    d = Diagram(1600, 236)
    d.row(
        22,
        (
            ("Taken away", "OpenFGA scaled\nto zero", "shield-check"),
            ("A write", "the catalog asks,\nnobody answers", "send"),
            ("503", "never a yes,\nnever a 403", "ban"),
            ("Back", "the next write\nis accepted", "circle-check"),
        ),
        strong=2,
        numbered=True,
    )
    d.save(path)


def _bus(path: Path) -> None:
    d = Diagram(1600, 450)
    d.tall(24, 120, 300, "A write", "makes\nversion 2", "git-commit-horizontal")
    d.tall(500, 120, 340, "A row: owed", "in Postgres, beside\nthe provenance", "database", strong=True)
    d.arrow([(324, 223), (500 - GAP, 223)])
    d.card(1176, 40, 400, "The bus is away", "nobody is told yet", "radio", bad=True)
    d.card(1176, 312, 400, "The bus is back", "the row is sent", "radio", outside=True)
    d.arrow([(840, 180), (1000, 180), (1000, 88), (1176 - GAP, 88)], "tries", (1000, 134))
    d.arrow([(840, 266), (1000, 266), (1000, 360), (1176 - GAP, 360)], "tries again", (1000, 313))
    d.save(path)


def _sign_in_and_secrets(path: Path) -> None:
    d = Diagram(1600, 420)
    rows = (
        (
            "Sign-in",
            "fingerprint",
            ("Accepted", "the keys are held", "circle-check"),
            ("503, never 401", "restarted, it has no keys", "ban"),
            ("Accepted", "no restart needed", "circle-check"),
        ),
        (
            "Secret store",
            "key-round",
            ("Writes land", "signed with the held key", "circle-check"),
            ("503, no commit", "the login has run out", "ban"),
            ("Writes land", "the key is read again", "circle-check"),
        ),
    )
    for x, label in ((372, "at first"), (798, "later"), (1224, "once it is back")):
        d.text(x + 176, 34, label, 22, weight=600, middle=True)
    for index, (name, icon, first, later, back) in enumerate(rows):
        y = 64 + index * 184
        d.card(24, y, 290, name, "is away", icon, outside=True)
        d.arrow([(314, y + 48), (372 - GAP, y + 48)])
        d.card(372, y, 368, *first)
        d.arrow([(740, y + 48), (798 - GAP, y + 48)])
        d.card(798, y, 368, *later, bad=True)
        d.arrow([(1166, y + 48), (1224 - GAP, y + 48)])
        d.card(1224, y, 352, *back)
    d.save(path)


def _killed(path: Path) -> None:
    d = Diagram(1600, 430)
    d.tall(24, 100, 280, "Four writers", "one table,\nno pause", "workflow", outside=True)
    d.tall(470, 100, 300, "The catalog", "killed with\nwrites under way", "circle-x", bad=True)
    d.arrow([(304, 203), (470 - GAP, 203)])
    d.arrow([(770, 203), (900, 203)], head=False)
    d.arrow([(900, 80), (900, 326)], head=False)
    d.arrow([(900, 80), (1010 - GAP, 80)])
    d.arrow([(900, 326), (1010 - GAP, 326)])
    d.card(1010, 32, 566, "The writer got an answer", "its version is there, exactly once", "circle-check")
    d.card(1010, 278, 566, "The answer was lost", "its version is there once, or not at all", "circle-help", strong=True)
    d.save(path)


def _loop(path: Path) -> None:
    d = Diagram(1600, 220)
    d.row(
        8,
        (
            ("A loop ends", "by an error\nnobody handles", "refresh-cw"),
            ("One log line", "with the name\nof the loop", "scroll-text"),
            ("The process ends", "with\ncode 70", "circle-x"),
            ("A new start", "made by\nKubernetes", "circle-check"),
        ),
        strong=2,
    )
    d.save(path)


def _deadline(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 108, 300, "A request", "no answer after\nfive minutes", "clock")
    d.tall(470, 108, 340, "Commit begun?", "past this point\nit may have landed", "git-commit-horizontal", strong=True)
    d.arrow([(324, 211), (470 - GAP, 211)])
    d.arrow([(810, 170), (910, 170), (910, 72), (1040 - GAP, 72)], "no", (910, 121))
    d.arrow([(810, 230), (910, 230), (910, 344), (1040 - GAP, 344)], "yes", (910, 287))
    d.card(1040, 24, 536, "503", "still running: look before you retry", "ban", bad=True)
    d.card(1040, 296, 536, "500", "outcome unknown: look before you retry", "circle-help", bad=True)
    d.save(path)


def _telemetry(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 16, 400, 408, "Sjöbod", "warehouse")
    d.card(52, 96, 344, "Catalog", "its own identity", "door-open")
    d.card(52, 268, 344, "Maintenance", "its own identity", "brush-cleaning")
    d.group(620, 16, 956, 408, "Your platform", "server", outside=True)
    d.tall(660, 122, 340, "Telemetry gateway", "checks who sends,\nsorts and passes on", "waypoints", outside=True)
    for index, (title, sub, name) in enumerate(
        (
            ("Logs and traces", "searched by a person", "scroll-text"),
            ("Figures", "watched by rules", "activity"),
            ("Audit trail", "kept on its own", "shield-check"),
        )
    ):
        y = 72 + index * 116
        d.card(1156, y, 396, title, sub, name, outside=True)
        d.arrow([(1080, y + 48), (1156 - GAP, y + 48)])
    d.arrow([(1000, 236), (1080, 236)], head=False)
    d.arrow([(1080, 120), (1080, 352)], head=False)
    d.arrow([(396, 144), (500, 144), (500, 200), (660 - GAP, 200)])
    d.arrow([(396, 316), (500, 316), (500, 270), (660 - GAP, 270)])
    d.save(path)


def _backup(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 1552, 230, "The read-only window: reads work, writes answer 503", "lock")
    w = 340
    cards = (
        ("Open it", "one value in git", "lock"),
        ("Wait", "until old keys end", "clock"),
        ("Copy", "all of it, in any order", "files"),
        ("Close it", "one value in git", "door-open"),
    )
    for index, (title, sub, name) in enumerate(cards):
        x = 56 + index * (w + 43)
        d.card(x, 92, w, title, sub, name, strong=index == 2)
        if index:
            d.arrow([(x - 43, 140), (x - GAP, 140)])
    middle = 56 + 2 * (w + 43) + w / 2
    d.arrow([(middle, 188), (middle, 278)], head=False)
    d.arrow([(284, 278), (1316, 278)], head=False)
    for x, title, sub, name in (
        (56, "Catalog's database", "records and provenance", "database"),
        (572, "OpenFGA's database", "every grant", "shield-check"),
        (1088, "Every bucket", "all the tables' files", "archive"),
    ):
        d.arrow([(x + 228, 278), (x + 228, 330 - GAP)])
        d.card(x, 330, 456, title, sub, name, outside=True)
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    actors = {
        "The drill": ("activity", True),
        "Your program": ("workflow", True),
        "Alert rule": ("activity", True),
        "On call": ("user", True),
        "Catalog": ("door-open", False),
        "Postgres": ("database", True),
        "S3 store": ("archive", True),
        "The bus": ("radio", True),
    }
    _ways(out / "12-ways.svg")
    steps(
        out / "12-store.svg",
        actors,
        (
            ("The drill", "S3 store", "scales it to zero, so it is gone"),
            ("Your program", "Catalog", "sends rows to insert"),
            ("Catalog", "S3 store", "tries, for a limited time"),
            ("Catalog", "Your program", "answers 503, in 60 seconds at most"),
            ("The drill", "S3 store", "starts it again"),
            ("Your program", "Catalog", "inserts again: accepted; the refused rows are absent"),
        ),
    )
    _openfga(out / "12-openfga.svg")
    _bus(out / "12-bus.svg")
    _sign_in_and_secrets(out / "12-sign-in.svg")
    _killed(out / "12-killed.svg")
    _loop(out / "12-loop.svg")
    _deadline(out / "12-deadline.svg")
    _telemetry(out / "12-telemetry.svg")
    steps(
        out / "12-night.svg",
        actors,
        (
            ("Alert rule", "On call", "CatalogEventsOwedAging, critical, with a link to the runbook"),
            ("On call", "On call", "reads the entry: what it means, where to look, what to do"),
            ("On call", "Catalog", "looks for events_relay_publish_failed in its log"),
            ("On call", "The bus", "finds that it is down, and brings it back"),
            ("Catalog", "The bus", "sends every event it owes, by itself"),
        ),
    )
    _backup(out / "12-backup.svg")
    steps(
        out / "12-bad-day.svg",
        actors,
        (
            ("The drill", "The bus", "takes all three of its servers away"),
            ("Your program", "Catalog", "appends twice: versions 2 and 3 are made"),
            ("The drill", "Catalog", "gives somebody reader: the grant is made"),
            ("Postgres", "Postgres", "holds what is owed, for 70 seconds"),
            ("The drill", "The bus", "starts it again"),
            ("Catalog", "The bus", "sends what it owes, the news of the grant as well"),
            ("The drill", "Catalog", "compares history with provenance: they agree, and no pod restarted"),
        ),
    )
