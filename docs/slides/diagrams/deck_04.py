"""The diagrams of deck 4, `04-the-catalog-one-door-to-every-table.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, MAGENTA, MUTED, NEUTRAL, TINT, Diagram, steps


ACTORS = {
    "Client": ("workflow", True),
    "Catalog": ("door-open", False),
    "OpenFGA": ("shield-check", True),
    "Postgres": ("database", True),
    "S3 store": ("archive", True),
}


def _part(d: Diagram, box: tuple[float, float, float, float], text: str, *, strong: bool = False) -> None:
    """One part of a table's name, in letters larger than a card's."""
    x, y, w, h = box
    d.front.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{TINT if strong else NEUTRAL}" stroke="{MAGENTA if strong else HAIR}" stroke-width="2"/>'
    )
    d.fits(text, 34, 600, w - 20)
    d.text(x + w / 2, y + h / 2 + 12, text, 34, weight=600, color=MAGENTA if strong else INK, middle=True)


def _a_shared_contract(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 420, 424, "Clients", "workflow", outside=True)
    d.card(52, 74, 364, "pylance", "Python", "file-code", outside=True)
    d.card(52, 190, 364, "lancedb", "Python and others", "file-code", outside=True)
    d.card(52, 306, 364, "Your own", "from the specification", "file-code", outside=True)
    d.group(604, 8, 392, 424, "Lance Namespace", "scroll-text", outside=True)
    d.tall(632, 112, 336, "54 operations", "paths, bodies,\nand 24 error codes", "scroll-text", strong=True)
    d.group(1156, 8, 420, 424, "Catalogs", "door-open", outside=True)
    d.card(1184, 74, 364, "Sjöbod", "answers over HTTP", "door-open")
    d.card(1184, 190, 364, "A directory", "Lance's own, in the library", "folder", outside=True)
    d.card(1184, 306, 364, "Another catalog", "as much as it serves", "server", outside=True)
    d.arrow([(444, 215), (632 - GAP, 215)], "speak", (524, 215))
    d.arrow([(1156, 215), (968 + GAP, 215)], "serve", (1076, 215))
    d.save(path)


def _a_request(path: Path) -> None:
    steps(
        path,
        ACTORS,
        [
            ("Client", "Catalog", "Create research$bronze$recordings, with a signed token"),
            ("Catalog", "Catalog", "Who are you? Check the token's signature, issuer, audience and end. If not: 401"),
            ("Catalog", "OpenFGA", "May Alice create a table in research$bronze? If not: 403"),
            ("Catalog", "Postgres", "Make a new id for the table, and record it with its place"),
            ("Catalog", "OpenFGA", "Write the grant: Alice owns this id"),
            ("Catalog", "S3 store", "Record the name, and write the rows as version 1"),
        ],
        width=1360,
    )


def _names(path: Path) -> None:
    d = Diagram(1600, 440)
    _part(d, (60, 16, 420, 76), "research", strong=True)
    _part(d, (560, 16, 420, 76), "bronze")
    _part(d, (1060, 16, 480, 76), "recordings")
    d.text(520, 66, "$", 34, weight=600, color=MUTED, middle=True)
    d.text(1020, 66, "$", 34, weight=600, color=MUTED, middle=True)
    d.card(40, 190, 460, "The warehouse", "one bucket of your store", "warehouse", strong=True)
    d.card(540, 190, 460, "The namespace", "may hold namespaces", "folder-tree")
    d.card(1040, 190, 520, "The table", "a name in that namespace", "table-2")
    for x in (270, 770, 1300):
        d.arrow([(x, 92), (x, 190 - GAP)])
    d.card(40, 338, 720, "research$bronze$recordings", "in the bucket of research", "table-2")
    d.card(800, 338, 760, "archive$bronze$recordings", "another table, in another bucket", "table-2")
    d.save(path)


def _an_id(path: Path) -> None:
    d = Diagram(1600, 440)
    d.tall(24, 112, 420, "The name", "research$bronze$\nrecordings", "type")
    d.tall(600, 112, 400, "The table's id", "1e925284-c7f5-…\nmade by the catalog", "fingerprint", strong=True)
    d.arrow([(444, 215), (600 - GAP, 215)], "leads to")
    d.arrow([(1000, 215), (1060, 215)], head=False)
    d.arrow([(1060, 64), (1060, 376)], head=False)
    for index, (title, sub, name) in enumerate(
        (
            ("Its directory", "in the bucket: <id>/", "folder"),
            ("Its grants", "table:<id>", "shield-check"),
            ("Its keys", "limited to <id>/", "key-round"),
            ("Its history", "who made it, from what", "scroll-text"),
        )
    ):
        y = 16 + index * 104
        d.arrow([(1060, y + 48), (1120 - GAP, y + 48)])
        d.card(1120, y, 456, title, sub, name)
    d.save(path)


def _rename(path: Path) -> None:
    steps(
        path,
        ACTORS,
        [
            ("Client", "Catalog", "Rename recordings to pier_recordings"),
            ("Catalog", "Postgres", "Write on the table's row: a rename is under way, to this name"),
            ("Catalog", "S3 store", "Take the old name out of the warehouse's list of names"),
            ("Catalog", "S3 store", "Put the new name in, with the same directory"),
            ("Catalog", "Postgres", "The rename is done"),
        ],
        width=1280,
    )


def _one_place(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 640, 424, "The bucket", "archive", outside=True)
    d.card(56, 74, 576, "import/", "a directory", "folder", outside=True)
    d.card(100, 190, 532, "import/field-day/", "registered as a table", "table-2", strong=True)
    d.card(144, 306, 488, "import/field-day/data/", "that table's files", "files", outside=True)
    for y, title, sub, bad in (
        (74, "Register import/", "refused: it holds a table", True),
        (190, "Register import/field-day/ again", "refused: a table is there", True),
        (306, "Register import/field-day/data/", "refused: it lies inside a table", True),
    ):
        d.card(880, y, 696, title, sub, "ban", bad=bad)
        d.arrow([(880, y + 48), (632 + GAP, y + 48)])
    d.save(path)


def _a_stock_commit(path: Path) -> None:
    steps(
        path,
        ACTORS,
        [
            ("Client", "Catalog", "Where is the table? The answer has a key, and says: commits go through me"),
            ("Client", "S3 store", "Puts the new data files"),
            ("Client", "S3 store", "Puts the manifest under a waiting name: ….manifest-33b39303-…"),
            ("Client", "Catalog", "Make this version 2"),
            ("Catalog", "S3 store", "Reads the waiting manifest and judges it"),
            ("Catalog", "S3 store", "Puts it as version 2, if nobody else has"),
        ],
        width=1360,
    )


def _a_minted_key(path: Path) -> None:
    steps(
        path,
        ACTORS | {"Kubernetes": ("boxes", True)},
        [
            ("Kubernetes", "Catalog", "Gives the pod a token that says which service it is"),
            ("Client", "Catalog", "I want to write to recordings"),
            ("Catalog", "OpenFGA", "May Alice write to it?"),
            ("Catalog", "S3 store", "Here is my token. Give me a 15-minute key for this one table"),
            ("S3 store", "Catalog", "Checks the token with Kubernetes' public keys, and answers a key"),
            ("Catalog", "Client", "Passes the key on"),
        ],
        width=1360,
    )


def _no_store_key(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 460, 424, "In the catalog's pod", "server")
    d.card(52, 74, 404, "Its own token", "valid for 10 minutes", "fingerprint")
    d.card(52, 190, 404, "A store session", "an hour at most", "clock", strong=True)
    d.card(52, 306, 404, "A store key", "there is none", "circle-x", outside=True)
    d.group(560, 8, 1016, 424, "Somebody breaks in", "circle-help", outside=True)
    d.card(592, 74, 952, "While they are inside, every table's files", "the catalog may open them all, so they may too", "folder", bad=True)
    d.card(592, 190, 952, "Once they are out, for about an hour", "a token or session they copied works until it ends", "clock", bad=True)
    d.card(592, 306, 952, "After that, nothing", "no lasting key was there to copy", "shield-check")
    d.save(path)


def _no_key_given(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 1552, 204, "recordings: no column is classified", "table-2")
    d.group(24, 228, 1552, 204, "speakers: the column name is classified as personal", "table-2")
    d.card(56, 82, 400, "Client", "asks for a key", "workflow", outside=True)
    d.card(1144, 82, 400, "S3 store", "its files", "archive", outside=True)
    d.arrow([(456, 130), (1144 - GAP, 130)], "reads files itself, with the key", (800, 130))
    d.card(56, 302, 400, "Client", "gets no key", "workflow", outside=True)
    d.card(600, 302, 400, "Catalog", "reads the rows for it", "door-open", strong=True)
    d.card(1144, 302, 400, "S3 store", "its files", "archive", outside=True)
    d.arrow([(456, 350), (600 - GAP, 350)], "asks")
    d.arrow([(1000, 350), (1144 - GAP, 350)], "reads")
    d.save(path)


def _two_deployments(path: Path) -> None:
    d = Diagram(1600, 430)
    d.tall(24, 112, 300, "Client", "knows one\naddress", "workflow", outside=True)
    d.group(460, 8, 500, 414, "catalog", "server")
    d.card(492, 74, 436, "Decides and commits", "permissions, names, keys", "shield-check")
    d.card(492, 190, 436, "Passes rows on", "the request as it came", "door-open", strong=True)
    d.card(492, 306, 436, "Runs the timers", "and answers the console", "clock")
    d.group(1096, 8, 480, 414, "catalog-rows", "server")
    d.card(1128, 74, 416, "Checks it all again", "who you are, and may you", "shield-check")
    d.card(1128, 190, 416, "Reads and writes rows", "query, insert, update", "table-2", strong=True)
    d.card(1128, 306, 416, "Has its own memory", "a full pod ends alone", "boxes")
    d.arrow([(324, 238), (492 - GAP, 238)])
    d.arrow([(928, 238), (1128 - GAP, 238)], "whole", (1028, 238))
    d.save(path)


def _sent_twice(path: Path) -> None:
    steps(
        path,
        ACTORS,
        [
            ("Client", "Catalog", "Insert one row, with Idempotency-Key 473a2bbb-…"),
            ("Catalog", "Postgres", "Take the key: nobody has used it"),
            ("Catalog", "Client", "Version 3, one row. The answer is lost on the way"),
            ("Client", "Catalog", "The same request, with the same key"),
            ("Catalog", "Postgres", "The key has an answer already"),
            ("Catalog", "Client", "Version 3, one row. Nothing was written this time"),
        ],
        width=1280,
    )


def _follow(path: Path) -> None:
    steps(
        path,
        ACTORS,
        [
            ("Client", "Catalog", "POST …/declare: 200, the name is reserved, with a place and a key"),
            ("Client", "Catalog", "POST …/version/list: 404, there is no version yet"),
            ("Client", "S3 store", "PUT data/0101….lance, 9 402 bytes"),
            ("Client", "Catalog", "POST …/version/list: still 404"),
            ("Client", "S3 store", "PUT _transactions/0-….txn, 458 bytes"),
            ("Client", "S3 store", "PUT _versions/….manifest-87492394-…, 1 031 bytes"),
            ("Client", "Catalog", "POST …/version/create: version 1 stands"),
        ],
        width=1360,
    )


def _limits(path: Path) -> None:
    d = Diagram(1600, 360)
    for index, (title, sub, name) in enumerate(
        (
            ("It cannot call a key back", "one given out works until it ends", "key-round"),
            ("It hides no column", "whoever may read a table reads all of it", "eye"),
            ("It cannot stop an overwrite", "a writer's key can replace a data file", "file-text"),
            ("It commits one table at a time", "two tables are two commits", "table-2"),
            ("It builds nothing", "no index, no compaction", "boxes"),
            ("It is no query engine", "large reads belong on your compute", "search"),
        )
    ):
        d.card(24 + index % 2 * 788, 8 + index // 2 * 116, 764, title, sub, name, bad=index < 4)
    d.save(path)


def draw(out: Path) -> None:
    """Write the diagrams of the deck into `out`."""
    _a_shared_contract(out / "04-a-shared-contract.svg")
    _a_request(out / "04-a-request.svg")
    _names(out / "04-names.svg")
    _an_id(out / "04-an-id.svg")
    _rename(out / "04-rename.svg")
    _one_place(out / "04-one-place.svg")
    _a_stock_commit(out / "04-a-stock-commit.svg")
    _a_minted_key(out / "04-a-minted-key.svg")
    _no_store_key(out / "04-no-store-key.svg")
    _no_key_given(out / "04-no-key-given.svg")
    _two_deployments(out / "04-two-deployments.svg")
    _sent_twice(out / "04-sent-twice.svg")
    _follow(out / "04-follow.svg")
    _limits(out / "04-limits.svg")
