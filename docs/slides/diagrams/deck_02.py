"""The diagrams of deck 2, `02-bring-your-own-pipeline.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


def _yours(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 16, 700, 408, "Yours", "server", outside=True)
    own = (
        ("Scheduler", "when it runs", "clock"),
        ("Compute", "where it runs", "server"),
        ("Code", "what it does", "file-code"),
        ("Models", "if it has any", "sparkles"),
    )
    for index, (title, sub, name) in enumerate(own):
        d.card(52 + index % 2 * 332, 100 + index // 2 * 172, 312, title, sub, name, outside=True)
    d.group(1000, 16, 576, 408, "What the catalog needs from it", "door-open")
    for index, (title, sub, name) in enumerate(
        (("A token", "who is asking", "fingerprint"), ("A run", "which job wrote this", "workflow"), ("Its inputs", "what it was made from", "git-merge"))
    ):
        d.card(1028, 72 + index * 114, 520, title, sub, name, strong=index == 0)
    d.arrow([(724, 220), (1000 - GAP, 220)], "HTTPS", (862, 220))
    d.save(path)


def _two_ways(path: Path) -> None:
    d = Diagram(1600, 500)
    d.tall(24, 154, 300, "Your pipeline", "rows in\nmemory", "workflow", outside=True)
    d.tall(660, 16, 320, "Catalog", "writes the files\nand commits", "door-open", strong=True)
    d.tall(1276, 154, 300, "S3 store", "the table's\nfiles", "archive", outside=True)
    d.arrow([(324, 200), (430, 200), (430, 80), (660 - GAP, 80)], "send the rows", (500, 80))
    d.arrow([(980, 119), (1160, 119), (1160, 220), (1276 - GAP, 220)])
    d.arrow(
        [(324, 300), (430, 300), (430, 420), (1160, 420), (1160, 300), (1276 - GAP, 300)],
        "or write the files, with a key for one table",
        (795, 420),
        dashed=True,
    )
    d.arrow([(324, 262), (820, 262), (820, 222 + GAP)], "and ask for the commit", (600, 262), dashed=True)
    d.save(path)


def _inputs(path: Path) -> None:
    d = Diagram(1600, 300)
    d.tall(24, 60, 400, "recordings", "version 1\nread", "table-2")
    d.tall(600, 60, 400, "split-recordings", "one run, with\nan id of its own", "workflow", outside=True)
    d.tall(1176, 60, 400, "segments", "version 1\nwritten", "table-2", strong=True)
    d.arrow([(424, 163), (600 - GAP, 163)], "input", (512, 163))
    d.arrow([(1000, 163), (1176 - GAP, 163)], "commit", (1088, 163))
    d.save(path)


def _again(path: Path) -> None:
    steps(
        path,
        {"Your pipeline": ("workflow", True), "Catalog": ("door-open", False)},
        (
            ("Your pipeline", "Catalog", "Insert these rows. The request carries a key: 8264ca0e…"),
            ("Catalog", "Catalog", "Commits version 6, and remembers the key with its answer."),
            ("Catalog", "Your pipeline", "“version 6”. The network drops the answer."),
            ("Your pipeline", "Catalog", "Sends the same request again, with the same key."),
            ("Catalog", "Your pipeline", "“version 6”, the first answer once more. No row is added."),
        ),
    )


def _two_writers(path: Path) -> None:
    d = Diagram(1600, 500)
    d.text(48, 36, "both start from the same version", 24, weight=600)
    d.text(900, 36, "what the second one gets", 24, weight=600)
    cases = (
        ("Append and append", "new files, nothing shared", "files", "Both land", "one version after the other", "circle-check", False),
        ("Update other rows", "rows 10 and 1", "list-checks", "Both land", "Lance fits them together", "circle-check", False),
        ("Update the same row", "row 1, twice", "git-compare", "Done again", "on the new version, by the library", "refresh-cw", False),
        ("Append after an overwrite", "the table was replaced", "trash-2", "Refused", "read again and build it anew", "circle-x", True),
    )
    for index, (title, sub, name, outcome, detail, mark, bad) in enumerate(cases):
        y = 60 + index * 110
        d.card(24, y, 640, title, sub, name, outside=True)
        d.arrow([(664, y + 48), (876 - GAP, y + 48)])
        d.card(876, y, 700, outcome, detail, mark, bad=bad)
    d.save(path)


def _workers(path: Path) -> None:
    d = Diagram(1600, 380)
    for index in range(3):
        y = 16 + index * 124
        d.card(24, y, 460, f"Worker {index + 1}", "writes its own files", "server", outside=True)
        d.arrow([(484, y + 48), (580, y + 48)], head=False)
    d.arrow([(580, 64), (580, 312)], head=False)
    d.arrow([(580, 188), (760 - GAP, 188)], "file lists", (664, 188))
    d.tall(760, 85, 320, "One process", "collects the lists", "list-checks", outside=True)
    d.arrow([(1080, 188), (1256 - GAP, 188)], "commit", (1166, 188))
    d.tall(1256, 85, 320, "Catalog", "one new version", "door-open", strong=True)
    d.save(path)


def _blobs(path: Path) -> None:
    d = Diagram(1600, 380)
    d.group(24, 16, 900, 348, "recordings, as rows", "table-2")
    d.tall(52, 92, 250, "id", "1, 2\n ", "list-checks")
    d.tall(326, 92, 250, "station", "pier, pier\n ", "type")
    d.tall(600, 92, 296, "audio", "how long, and\nwhere the bytes are", "music", strong=True)
    d.group(1100, 16, 476, 348, "The bytes", "archive")
    d.card(1128, 80, 420, "Small sound", "beside the rows", "file-text")
    d.card(1128, 228, 420, "Large sound", "in .blob files beside them", "files")
    d.arrow([(896, 195), (1010, 195)], head=False)
    d.arrow([(1010, 128), (1010, 276)], head=False)
    d.arrow([(1010, 128), (1128 - GAP, 128)])
    d.arrow([(1010, 276), (1128 - GAP, 276)])
    d.save(path)


def _twice(path: Path) -> None:
    steps(
        path,
        {"Feed": ("rss", False), "Your pipeline": ("workflow", True), "Your own notes": ("book-open", True)},
        (
            ("Feed", "Your pipeline", "Here is event 77bb63f8…, version 3 of recordings."),
            ("Your pipeline", "Your own notes", "Is 77bb63f8… there? No. Do the work, then write it down."),
            ("Feed", "Your pipeline", "Here is event 77bb63f8…, version 3 of recordings."),
            ("Your pipeline", "Your own notes", "Is 77bb63f8… there? Yes. Do nothing."),
        ),
    )


def _tag(path: Path) -> None:
    d = Diagram(1600, 270)
    for index, (title, sub) in enumerate((("Version 1", "checked"), ("Version 2", "checked"), ("Version 3", "nobody has looked yet"))):
        x = 24 + index * 540
        d.card(x, 16, 472, title, sub, "git-commit-horizontal", strong=index == 1)
        if index:
            d.arrow([(x - 68, 64), (x - GAP, 64)])
    d.card(564, 162, 472, "stable", "what readers open", "tag")
    d.arrow([(800, 162), (800, 112 + GAP)])
    d.arrow([(260, 230), (260, 112 + GAP)], dashed=True)
    d.arrow([(564, 230), (260, 230)], "was here before", (400, 230), dashed=True, head=False)
    d.save(path)


def _due(path: Path) -> None:
    d = Diagram(1600, 236)
    cards = (
        ("Maintenance", "measures each table\nafter its commits", "brush-cleaning"),
        ("The due list", "what each table\nneeds, in order", "list-checks"),
        ("Your job", "does it, on compute\nyou size yourself", "server"),
        ("Catalog", "judges the commit,\nas it does any other", "door-open"),
    )
    for index, (title, sub, name) in enumerate(cards):
        x = 24 + index * 404
        d.tall(x, 12, 340, title, sub, name, strong=index == 1, outside=index == 2)
        if index:
            d.arrow([(x - 64, 115), (x - GAP, 115)])
    d.save(path)


def _one_run(path: Path) -> None:
    steps(
        path,
        {
            "The pipeline": ("workflow", True),
            "raw": ("table-2", False),
            "cleaned": ("table-2", False),
            "The feed": ("rss", False),
            "A reader": ("book-open", True),
        },
        (
            ("The pipeline", "raw", "Writes 4 rows with the Lance library, then 4 more. Each commit names a run."),
            ("The feed", "The pipeline", "“raw is at version 2”."),
            ("The pipeline", "cleaned", "Sends 8 rows to the catalog, naming a new run and its input: raw, version 2."),
            ("The pipeline", "cleaned", "Tags version 1 as stable, then adds 16 rows."),
            ("A reader", "cleaned", "Opens stable: still 8 rows, while the newest version has 24."),
            ("The pipeline", "cleaned", "Moves the tag to version 2. The reader now gets 24."),
        ),
    )


def draw(out: Path) -> None:
    """Write every diagram of the deck into `out`."""
    _yours(out / "02-yours.svg")
    _two_ways(out / "02-two-ways.svg")
    _inputs(out / "02-inputs.svg")
    _again(out / "02-again.svg")
    _two_writers(out / "02-two-writers.svg")
    _workers(out / "02-workers.svg")
    _blobs(out / "02-blobs.svg")
    _twice(out / "02-twice.svg")
    _tag(out / "02-tag.svg")
    _due(out / "02-due.svg")
    _one_run(out / "02-one-run.svg")
