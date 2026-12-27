"""The diagrams of deck 6, `06-who-may-do-what.md`."""

from collections.abc import Collection
from pathlib import Path

from svgkit import GAP, Diagram, steps


def _two_questions(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 12, 300, "A request", "carries\na token", "send", outside=True)
    d.tall(460, 12, 320, "Who are you?", "read from\nthe token", "fingerprint")
    d.tall(916, 12, 320, "May you?", "asked of\nOpenFGA", "shield-check", strong=True)
    d.tall(1372, 12, 204, "Done", "the request\nis served", "circle-check")
    d.arrow([(324, 115), (460 - GAP, 115)])
    d.arrow([(780, 115), (916 - GAP, 115)], "yes", (846, 115))
    d.arrow([(1236, 115), (1372 - GAP, 115)], "yes", (1302, 115))
    d.card(440, 328, 360, "401", "no valid token", "ban", bad=True)
    d.card(896, 328, 360, "403 or 404", "no right to it", "ban", bad=True)
    d.arrow([(620, 218), (620, 328 - GAP)], "no", (620, 268))
    d.arrow([(1076, 218), (1076, 328 - GAP)], "no", (1076, 268))
    d.save(path)


def _relationships(path: Path) -> None:
    d = Diagram(1600, 470)
    d.card(24, 24, 380, "dex~alice", "a person", "user", outside=True)
    d.card(24, 344, 380, "dex~bob", "a person", "user", outside=True)
    d.card(1176, 24, 400, "bronze", "a namespace", "folder")
    d.card(1176, 344, 400, "recordings", "a table", "table-2", strong=True)
    d.arrow([(404, 72), (1176 - GAP, 72)], "is an owner of", (790, 72))
    d.arrow([(404, 392), (1176 - GAP, 392)], "is a reader of", (790, 392))
    d.arrow([(1376, 120), (1376, 344 - GAP)], "is the parent of", (1376, 226))
    d.arrow([(300, 120), (300, 232), (1010, 232), (1010, 360), (1176 - GAP, 360)], "so Alice is an owner here too", (640, 232), dashed=True)
    d.save(path)


def _model(path: Path) -> None:
    d = Diagram(1600, 500)
    bottoms = d.row(
        12,
        (
            ("Project", "a tenant:\nits people", "building-2"),
            ("Warehouse", "one bucket\nin the store", "warehouse"),
            ("Namespace", "a folder, may\nhold folders", "folder"),
            ("Table", "one Lance\ntable", "table-2"),
        ),
        gap=56,
    )
    xs = [x for x, _ in bottoms]
    bottom = bottoms[0][1]
    d.card(xs[0] - 172, 372, 344, "Role", "a named group", "users", strong=True)
    d.arrow([(xs[0], bottom), (xs[0], 372 - GAP)], "makes", (xs[0], (bottom + 372) / 2))
    d.arrow([(xs[0] + 172, 420), (xs[3], 420), (xs[3], bottom + GAP)])
    for x in xs[1:3]:
        d.arrow([(x, 420), (x, bottom + GAP)])
    d.pill(((xs[1] + xs[2]) / 2, 420), "may be given a right on any of them")
    d.save(path)


def _ladder(path: Path) -> None:
    d = Diagram(1600, 560)
    rungs = (
        ("Owner", "gives access to others", "key-round"),
        ("Modifier", "drops, restores, renames, protects, sets the contract", "scroll-text"),
        ("Writer", "adds, changes and deletes rows", "table-2"),
        ("Reader", "reads rows", "book-open"),
        ("Describer", "sees the name, the columns and the history", "eye"),
    )
    for index, (title, sub, name) in enumerate(rungs):
        d.card(24 + index * 150, 8 + index * 110, 952, title, sub, name, strong=index == 0)
    d.arrow([(976, 56), (1500, 56), (1500, 448 - GAP)], "holds all below", (1240, 56))
    d.save(path)


def _tree(path: Path, *, strong: Collection[str], hidden: Collection[str], notes: dict[str, str], who: tuple[str, str], grant_on: str) -> None:
    """The warehouse `research` with its two namespaces and three tables, and one caller's grant on one of them."""
    d = Diagram(1600, 520)
    places = {
        "research": (420, 206, "warehouse"),
        "bronze": (820, 74, "folder"),
        "silver": (820, 396, "folder"),
        "recordings": (1236, 8, "table-2"),
        "stations": (1236, 140, "table-2"),
        "segments": (1236, 396, "table-2"),
    }
    widths = {"research": 300, "bronze": 320, "silver": 320}
    for name, (x, y, icon) in places.items():
        d.card(x, y, widths.get(name, 340), name, notes[name], icon, strong=name in strong, outside=name in hidden)
    for y in (122, 424):
        d.arrow([(720, 254), (770, 254), (770, y), (820 - GAP, y)])
    for y in (56, 188):
        d.arrow([(1140, 122), (1188, 122), (1188, y), (1236 - GAP, y)])
    d.arrow([(1140, 444), (1236 - GAP, 444)])
    d.card(24, 396, 330, who[0], who[1], "user", outside=True)
    x, y, _ = places[grant_on]
    if grant_on == "silver":
        d.arrow([(354, 466), (x - GAP, 466)], "writer", (570, 466))
    else:
        d.arrow([(189, 396), (189, 26), (x - GAP, 26)], "reader", (600, 26))
    d.save(path)


def _role(path: Path) -> None:
    d = Diagram(1600, 340)
    for index, name in enumerate(("dex~erin", "dex~frank")):
        d.card(24, 16 + index * 208, 360, name, "a person", "user", outside=True)
        d.arrow([(384, 64 + index * 208), (490, 64 + index * 208)], head=False)
    d.arrow([(490, 64), (490, 272)], head=False)
    d.arrow([(490, 168), (610 - GAP, 168)])
    d.tall(610, 65, 340, "audio-team", "a role of the\nproject research", "users", strong=True)
    d.arrow([(950, 168), (1236 - GAP, 168)], "writer of", (1090, 168))
    d.tall(1236, 65, 340, "silver", "and every\ntable in it", "folder")
    d.save(path)


def _tiers(path: Path) -> None:
    d = Diagram(1600, 470)
    rows = (
        ("Describer", "sees, reads no row", "eye", "No key", "", "circle-x", "nothing"),
        ("Reader", "reads rows", "book-open", "Read key", "", "key-round", "get this table's files"),
        ("Writer", "changes rows", "table-2", "Write key", "", "key-round", "get, and put new files"),
        ("Maintenance", "Sjöbod's own worker", "brush-cleaning", "Maintain key", "", "key-round", "get and delete"),
    )
    for index, (rung, sub, icon, key, _, key_icon, allows) in enumerate(rows):
        y = 8 + index * 118
        d.card(24, y, 420, rung, sub, icon)
        d.arrow([(444, y + 48), (570 - GAP, y + 48)])
        d.card(570, y, 380, key, "no session at all" if index == 0 else "for one table", key_icon, strong=index == 2)
        d.arrow([(950, y + 48), (1076 - GAP, y + 48)])
        d.card(1076, y, 500, allows, "of the files in the bucket" if index == 0 else "and the store refuses the rest", "archive", outside=True)
    d.save(path)


def _classified(path: Path) -> None:
    d = Diagram(1600, 430)
    d.tall(24, 109, 380, "recordings", "column speaker\nmarked pii", "tag", strong=True)
    d.arrow([(404, 212), (500, 212)], head=False)
    d.arrow([(500, 80), (500, 344)], head=False)
    d.arrow([(500, 80), (600 - GAP, 80)])
    d.arrow([(500, 344), (600 - GAP, 344)])
    d.card(600, 32, 420, "A key to its files", "for the bucket", "key-round")
    d.card(600, 296, 420, "Rows by request", "through the catalog", "door-open")
    d.arrow([(1020, 80), (1140 - GAP, 80)])
    d.arrow([(1020, 344), (1140 - GAP, 344)])
    d.card(1140, 32, 436, "Withheld", "from the owner too", "ban", bad=True)
    d.card(1140, 296, 436, "Served", "speaker with the rest", "circle-check")
    d.save(path)


def draw(out: Path) -> None:
    """Draw every diagram of the deck into `out`."""
    _two_questions(out / "06-two-questions.svg")
    actors = {
        "Alice": ("user", True),
        "Bob": ("user", True),
        "Your program": ("workflow", True),
        "Sign-in": ("fingerprint", True),
        "Estate admin": ("user", True),
        "Dave": ("user", True),
        "Catalog": ("door-open", False),
        "OpenFGA": ("shield-check", True),
        "Audit trail": ("scroll-text", True),
    }
    steps(
        out / "06-oidc.svg",
        actors,
        (
            ("Your program", "Sign-in", "proves who it is"),
            ("Sign-in", "Your program", "answers a token: a short text, signed, with an end time"),
            ("Your program", "Catalog", "sends the token in the header of every request"),
            ("Catalog", "Sign-in", "fetches the public keys, again every five minutes"),
            ("Catalog", "Catalog", "checks the signature, who issued it, whom it is meant for, and its times"),
        ),
    )
    _relationships(out / "06-relationships.svg")
    _model(out / "06-model.svg")
    _ladder(out / "06-ladder.svg")
    _tree(
        out / "06-flows-down.svg",
        strong=("silver", "segments"),
        hidden=(),
        notes={
            "research": "warehouse",
            "bronze": "not reached",
            "silver": "the grant is here",
            "recordings": "not reached",
            "stations": "not reached",
            "segments": "may write",
        },
        who=("dex~erin", "one grant"),
        grant_on="silver",
    )
    _tree(
        out / "06-way-up.svg",
        strong=("recordings",),
        hidden=("silver", "stations", "segments"),
        notes={
            "research": "name and record",
            "bronze": "name and record",
            "silver": "not listed",
            "recordings": "may read",
            "stations": "not found, 404",
            "segments": "not listed",
        },
        who=("dex~bob", "one grant"),
        grant_on="recordings",
    )
    _role(out / "06-role.svg")
    steps(
        out / "06-listing.svg",
        actors,
        (
            ("Bob", "Catalog", "lists the tables of research$bronze"),
            ("Catalog", "OpenFGA", "may Bob see the namespace at all? yes"),
            ("Catalog", "OpenFGA", "which of its two tables may Bob see? one"),
            ("Catalog", "Audit trail", "judged 2, served 1"),
            ("Catalog", "Bob", "answers recordings, and nothing about the other one"),
        ),
    )
    steps(
        out / "06-no-answer.svg",
        actors,
        (
            ("Alice", "Catalog", "adds a row to research$silver$segments"),
            ("Catalog", "OpenFGA", "asks, and nobody is there"),
            ("Catalog", "OpenFGA", "asks again, three times in all"),
            ("Catalog", "Audit trail", "outcome failure, reason authz_unavailable"),
            ("Catalog", "Alice", "answers 503: try later. No row was written"),
        ),
    )
    _tiers(out / "06-tiers.svg")
    _classified(out / "06-classified.svg")
    steps(
        out / "06-follow.svg",
        actors,
        (
            ("Estate admin", "Catalog", "10:10:34.62  gives Dave reader on recordings, for six seconds"),
            ("Dave", "Catalog", "10:10:34.64  opens the table: allowed, with a read key"),
            ("OpenFGA", "OpenFGA", "10:10:40.58  the grant's time is over; nothing runs"),
            ("Dave", "Catalog", "10:10:41.18  opens it again: 403"),
            ("Audit trail", "Audit trail", "holds the grant, the two allows, the key and the refusal"),
        ),
    )
