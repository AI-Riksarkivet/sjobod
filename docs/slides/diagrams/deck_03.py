"""The diagrams of deck 3, `03-lance-underneath.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, LABEL, MAGENTA, MUTED, NEUTRAL, PANEL, RED, TINT, Diagram, Message, bars, sequence


def _box(d: Diagram, x: float, y: float, w: float, h: float, fill: str, *, stroke: str = "none", rx: float = 8) -> None:
    d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')


def _files_by_version(path: Path) -> None:
    """Which files each version's manifest names: a bar from the version that wrote a file to the last that names it."""
    operations = ["Overwrite", "Append", "Delete", "Merge", "Update", "Reserve", "Rewrite", "CreateIndex", "Project"]
    rows = [
        ("data/1110….lance", "rows 1 to 3", 1, 6, "850 B"),
        ("data/0110….lance", "rows 4 and 5", 2, 6, "850 B"),
        ("_deletions/0-2-6729….arrow", "skip row 2", 3, 4, "634 B"),
        ("data/0101….lance", "minutes of 1 to 3", 4, 6, "361 B"),
        ("data/10111….lance", "minutes of 4 and 5", 4, 6, "351 B"),
        ("_deletions/0-4-1317….arrow", "skip rows 2 and 3", 5, 6, "634 B"),
        ("data/10110….lance", "row 3 again", 5, 6, "725 B"),
        ("data/1010….lance", "all four, in one file", 7, 9, "1 227 B"),
        ("_indices/913f…/", "index on station", 8, 9, "751 B"),
    ]
    left, step, row_h, top = 560.0, 114.0, 44.0, 78.0
    d = Diagram(1600, top + row_h * len(rows) + 8)
    for index, operation in enumerate(operations):
        x = left + index * step
        d.back.append(f'<rect x="{x + 3}" y="4" width="{step - 6}" height="{top + row_h * len(rows)}" rx="10" fill="{PANEL}"/>')
        d.text(x + step / 2, 32, f"v{index + 1}", 22, weight=600, middle=True)
        d.fits(operation, 16, 400, step - 8)
        d.text(x + step / 2, 58, operation, 16, color=MUTED, middle=True)
    for index, (name, what, first, last, size) in enumerate(rows):
        y = top + index * row_h
        d.fits(name, 19, 600, 300)
        d.text(24, y + 28, name, 19, weight=600)
        d.text(336, y + 28, what, 18, color=MUTED)
        x = left + (first - 1) * step + 10
        w = (last - first + 1) * step - 20
        _box(d, x, y + 5, w, row_h - 10, MAGENTA if last == len(operations) else "#d9a5b7")
        d.text(x + w / 2, y + 28, size, 17, weight=600, color="#ffffff" if last == len(operations) else INK, middle=True)
    d.save(path)


def _grid(path: Path) -> None:
    """Version 5 of the small table, cell by cell: which data file holds what, and which rows are masked."""
    d = Diagram(1600, 540)
    left, cell, row_h = 400.0, 170.0, 44.0
    columns = [("id", "field 0"), ("station", "field 1"), ("seconds", "field 2"), ("minutes", "field 3")]
    xs = [left + index * cell + (44 if index == 3 else 0) for index in range(4)]
    for x, (name, field) in zip(xs, columns, strict=True):
        d.text(x + cell / 2, 26, name, 23, weight=600, middle=True)
        d.text(x + cell / 2, 50, field, 17, color=MUTED, middle=True)
    fragments = [
        (
            "Fragment 0",
            "_deletions/0-4-1317….arrow = [2, 1]",
            66.0,
            [("1", "pier", "1.5", "0.025"), ("2", "pier", "3.0", "0.025"), ("3", "pier", "4.5", "0.075")],
            (1, 2),
        ),
        ("Fragment 1", "nothing deleted", 256.0, [("4", "pier", "6.0", "0.1"), ("5", "pier", "7.5", "0.125")], ()),
        ("Fragment 2", "written by the update", 402.0, [("3", "quay", "4.5", "0.075")], ()),
    ]
    for index, (name, note, y, rows, dead) in enumerate(fragments):
        height = row_h * len(rows) + 16
        d.text(24, y + 30, name, 23, weight=600)
        d.text(24, y + 58, note, 17, color=MUTED)
        joined = index == len(fragments) - 1
        width = xs[3] + cell - left + 16 if joined else 3 * cell + 16
        _box(d, left - 8, y, width, height, "#ffffff", stroke=MAGENTA, rx=12)
        if not joined:
            _box(d, xs[3] - 8, y, cell + 16, height, "#ffffff", stroke=MAGENTA, rx=12)
        for offset, values in enumerate(rows):
            line = y + 8 + offset * row_h
            for x, value in zip(xs, values, strict=True):
                gone = offset in dead
                d.front.append(f'<rect x="{x + 3}" y="{line + 3}" width="{cell - 6}" height="{row_h - 6}" rx="6" fill="{NEUTRAL if gone else TINT}"/>')
                d.text(x + cell / 2, line + 29, value, 20, color=MUTED if gone else INK, middle=True)
            if offset in dead:
                d.front.append(
                    f'<line x1="{left + 6}" y1="{line + row_h / 2}" x2="{xs[3] + cell - 6}" y2="{line + row_h / 2}" stroke="{RED}" stroke-width="2.5"/>'
                )
        files = [
            ("1110….lance  +  0101….lance", "files of versions 1 and 4"),
            ("0110….lance  +  10111….lance", "files of versions 2 and 4"),
            ("10110….lance", "one file of version 5"),
        ]
        d.text(1190, y + 30, files[index][0], 20, weight=600)
        d.text(1190, y + 58, files[index][1], 17, color=MUTED)
    d.text(left, 510, "a frame is one data file", 18, weight=600, color=MAGENTA)
    d.text(xs[3] - 8, 510, "a line is a masked row", 18, weight=600, color=RED)
    d.save(path)


def _data_file(path: Path) -> None:
    """The bytes of one data file from the first to the last, not to scale."""
    d = Diagram(1600, 330)
    parts = [
        ("embedding", "102 400 000 B", "1 page, 1 buffer", "byte 0", 520, MAGENTA),
        ("id", "422 864 B", "2 buffers", "102 400 000", 180, "#cf87a0"),
        ("station", "79 240 B", "3 buffers", "102 822 912", 180, "#cf87a0"),
        ("seconds", "1 584 464 B", "2 buffers", "102 902 208", 180, "#cf87a0"),
        ("column metadata", "587 B", "positions, encodings", "104 486 720", 250, "#574d50"),
        ("footer", "220 B", "schema, offsets, LANC", "", 210, "#1f1a1c"),
    ]
    x = 24.0
    for name, size, inside, position, w, color in parts:
        _box(d, x, 60, w - 6, 130, color, rx=10)
        d.fits(name, 24, 600, w - 20)
        d.text(x + (w - 6) / 2, 106, name, 24, weight=600, color="#ffffff", middle=True)
        d.fits(inside, 18, 400, w - 16)
        d.text(x + (w - 6) / 2, 138, size, 19, color="#ffffff", middle=True)
        d.text(x + (w - 6) / 2, 166, inside, 18, color="#ffffff", middle=True)
        d.text(x + 2, 44, position, 17, color=LABEL)
        x += w
    y = 262.0
    d.arrow([(1440, 190), (1440, y), (1170 + 16, y), (1170 + 16, 190 + GAP)], "1  footer first", at=(1360, y))
    d.arrow([(1140, 190), (1140, y), (284, y), (284, 190 + GAP)], "2  row 150 000 is at byte 150 000 * 512", at=(712, y))
    d.save(path)


def _race(path: Path) -> None:
    actors = [("Writer A", "workflow", True), ("S3 store", "archive", True), ("Writer B", "workflow", True)]
    rows = [
        "Both opened version 1. Each writes its rows and its transaction, under names nobody else has",
        Message("Writer B", "S3 store", "PUT data/0111….lance, _transactions/1-f144….txn"),
        Message("Writer A", "S3 store", "PUT data/1010….lance, _transactions/1-1e16….txn"),
        "Both ask for the same name",
        Message("Writer A", "S3 store", "PUT _versions/…613.manifest, If-None-Match: *", strong=True),
        Message("S3 store", "Writer A", "200: version 2", reply=True),
        Message("Writer B", "S3 store", "PUT _versions/…613.manifest, If-None-Match: *", strong=True),
        Message("S3 store", "Writer B", "412 Precondition Failed", reply=True, bad=True),
        "B rebases: its data file stays, and only the manifest is built again",
        Message("Writer B", "S3 store", "GET _versions/…613.manifest: what did A do?"),
        Message("Writer B", "S3 store", "PUT _versions/…612.manifest, If-None-Match: *", strong=True),
        Message("S3 store", "Writer B", "200: version 3", reply=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _states(path: Path) -> None:
    d = Diagram(1600, 470)
    d.state(40, 40, 330, "planned", "read_version = n", strong=True)
    d.state(640, 40, 330, "try n + 1", "put-if-absent")
    d.state(1230, 40, 330, "committed", "a new version", end=True)
    d.state(640, 210, 330, "compare", "with each newer transaction")
    d.state(40, 370, 330, "retryable", "the table is untouched", bad=True)
    d.state(1230, 370, 330, "incompatible", "the table is untouched", bad=True)
    d.arrow([(370, 77), (640 - GAP, 77)], "files are written")
    d.arrow([(970, 77), (1230 - GAP, 77)], "the name was free")
    d.arrow([(770, 114), (770, 210 - GAP)], "412", at=(730, 162))
    d.arrow([(870, 210), (870, 114 + GAP)], "rebased, up to 20 times", at=(1010, 162))
    d.arrow([(640, 247), (205, 247), (205, 370 - GAP)], "it moved the rows I read", at=(400, 247))
    d.arrow([(970, 247), (1395, 247), (1395, 370 - GAP)], "it replaced the table", at=(1190, 247))
    d.arrow([(110, 370), (110, 114 + GAP)], "read again, plan again", at=(150, 310))
    d.save(path)


def _matrix(path: Path) -> None:
    """What the second writer gets, for each pair of operations, as measured."""
    names = ["Append", "Delete", "Update", "Merge", "Rewrite", "CreateIndex", "Overwrite"]
    outcomes = ["LLLRLLX", "LLLRRLX", "LLLRRLX", "RRRRRLX", "LRRRRRX", "LLLLRLX", "LLLLLLR"]
    d = Diagram(1600, 470)
    left, top, w, h = 330.0, 74.0, 176.0, 54.0
    d.text(24, 34, "Row: my commit.", 19, weight=600, color=MAGENTA)
    d.text(24, 60, "Column: theirs, landed first.", 19, weight=600, color=MAGENTA)
    for index, name in enumerate(names):
        d.text(left + index * w + w / 2, 50, name, 20, weight=600, middle=True)
        d.text(24, top + index * h + 34, name, 20, weight=600)
    looks = {"L": (TINT, INK, "lands"), "R": ("#cf87a0", "#ffffff", "retryable"), "X": (RED, "#ffffff", "incompatible")}
    for y, line in enumerate(outcomes):
        for x, outcome in enumerate(line):
            fill, ink, label = looks[outcome]
            _box(d, left + x * w + 3, top + y * h + 3, w - 6, h - 6, fill)
            d.text(left + x * w + w / 2, top + y * h + 34, label, 18, color=ink, middle=True)
    d.save(path)


def _addresses(path: Path) -> None:
    """One recording's id and address in three versions."""
    d = Diagram(1600, 330)
    versions = [("v1", "created", 0, 2, "2"), ("v5", "updated: written again", 2, 0, "8 589 934 592"), ("v7", "compacted", 3, 3, "12 884 901 891")]
    for index, (version, what, fragment, offset, address) in enumerate(versions):
        x = 24 + index * 530
        d.group(x, 8, 492, 314, f"{version}, {what}")
        for label, value, y, strong in (("_rowid", "2", 72, True), ("_rowaddr", address, 156, False)):
            _box(d, x + 24, y, 444, 64, MAGENTA if strong else "#ffffff", stroke=MAGENTA if strong else HAIR, rx=12)
            d.text(x + 44, y + 41, label, 21, weight=600, color="#ffffff" if strong else INK)
            d.text(x + 210, y + 41, value, 23, weight=600, color="#ffffff" if strong else INK)
        d.text(x + 28, 268, f"= {fragment} << 32 | {offset}", 22, weight=600, color=MUTED)
        d.text(x + 28, 298, f"fragment {fragment}, position {offset}", 19, color=MUTED)
        if index:
            d.arrow([(x - 38, 104), (x + 24 - GAP, 104)])
    d.save(path)


def _version_cost(path: Path) -> None:
    rows = [
        ("Overwrite: 200 000 rows", 104.49, "104.5 MB"),
        ("Append: 2 000 rows", 1.047, "1.05 MB"),
        ("Delete: 2 020 rows", 0.0078, "8 KB, no data file"),
        ("Merge: a column of doubles", 1.577, "1.58 MB"),
        ("Update: 202 rows", 0.120, "120 KB"),
        ("Rewrite: compaction", 106.10, "106.1 MB"),
        ("Project: drop the column", 0.028, "28 KB, no data file"),
    ]
    bars(path, rows, width=1280, name_w=360)


def _random_access(path: Path) -> None:
    rows = [
        ("Lance, 1 row", 0.017, "17 KB in 8 reads"),
        ("Lance, 100 rows", 0.999, "1.0 MB in 179 reads"),
        ("Lance, one column", 1.589, "1.6 MB in 3 reads"),
        ("Lance, everything", 104.49, "104.5 MB in 14 reads"),
        ("Parquet by row group, 1 row", 5.90, "5.9 MB"),
        ("Parquet by row group, 100 rows", 118.07, "118.1 MB"),
    ]
    bars(path, rows, width=1280, name_w=370)


def _blobs(path: Path) -> None:
    d = Diagram(1600, 400)
    d.group(24, 8, 760, 384, "1100….lance, 5 053 B: what a scan reads", "table-2")
    d.group(816, 8, 760, 384, "1100…/, a directory with the same name", "folder")
    for x, name in ((56, "id"), (130, "kind"), (330, "position"), (480, "size"), (640, "blob_id")):
        d.text(x, 82, name, 18, weight=600, color=MUTED)
    rows = [
        ("1", "0 inline", "0", "4 000", "0"),
        ("2", "1 packed", "0", "200 000", "1"),
        ("3", "1 packed", "200 000", "300 000", "1"),
        ("4", "2 dedicated", "0", "6 000 000", "2"),
    ]
    for index, row in enumerate(rows):
        y = 98 + index * 70
        _box(d, 44, y, 720, 58, "#ffffff", stroke=HAIR, rx=10)
        for x, value in zip((56, 130, 330, 480, 640), row, strict=True):
            d.text(x, y + 37, value, 21, weight=600 if x == 130 else 400)
    d.card(870, 178, 672, "1000….blob", "500 000 B, two values one after the other", "boxes")
    d.card(870, 290, 672, "0100….blob", "6 000 000 B, one value", "file-text")
    d.card(870, 66, 672, "in the .lance file itself", "4 000 B, outside the column's page", "table-2")
    d.arrow([(764, 127), (870 - GAP, 127)])
    d.arrow([(764, 197), (820, 197), (820, 226), (870 - GAP, 226)])
    d.arrow([(764, 267), (820, 267), (820, 226), (870 - GAP, 226)], head=False)
    d.arrow([(764, 337), (870 - GAP, 337)])
    d.save(path)


def _index(path: Path) -> None:
    d = Diagram(1600, 330)
    d.group(24, 8, 1552, 314, "Three fragments, one index. fragment_bitmap = {0}: it was built on fragment 0")
    for x, w, title, sub, covered in (
        (60, 860, "Fragment 0", "200 000 rows", True),
        (940, 290, "Fragment 1", "20 000 rows", False),
        (1250, 290, "Fragment 2", "20 000 rows", False),
    ):
        d.card(x, 62, w, title, sub, "table-2", outside=not covered)
    d.card(60, 206, 860, "_indices/7a79…/", "page_lookup.lance 2 KB, page_data.lance 846 KB", "search", strong=True)
    d.arrow([(490, 206), (490, 158 + GAP)])
    d.card(940, 206, 600, "read in full", "5.6 MB, for one row", "eye", bad=True)
    d.arrow([(1085, 206), (1085, 158 + GAP)])
    d.arrow([(1395, 206), (1395, 158 + GAP)])
    d.save(path)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _files_by_version(out / "03-files-by-version.svg")
    _grid(out / "03-grid.svg")
    _data_file(out / "03-data-file.svg")
    _race(out / "03-race.svg")
    _states(out / "03-states.svg")
    _matrix(out / "03-matrix.svg")
    _addresses(out / "03-addresses.svg")
    _version_cost(out / "03-version-cost.svg")
    _random_access(out / "03-random-access.svg")
    _blobs(out / "03-blobs.svg")
    _index(out / "03-index.svg")
