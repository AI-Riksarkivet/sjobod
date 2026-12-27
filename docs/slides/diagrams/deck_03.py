"""The diagrams of deck 3, `03-lance-underneath.md`."""

from collections.abc import Sequence
from pathlib import Path

from svgkit import GAP, HAIR, INK, MAGENTA, MUTED, NEUTRAL, PANEL, TINT, Diagram, steps


def _cell(
    d: Diagram, box: tuple[float, float, float, float], text: str, *, fill: str = "#ffffff", color: str = INK, size: float = 20, weight: int = 400
) -> None:
    """A plain box with one centred line, for the rows and columns a card is too large for."""
    x, y, w, h = box
    border = MAGENTA if fill == TINT else HAIR
    d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{border}" stroke-width="1.5"/>')
    d.fits(text, size, weight, w - 12)
    d.text(x + w / 2, y + h / 2 + size * 0.35, text, size, weight=weight, color=color, middle=True)


def _directory(path: Path) -> None:
    d = Diagram(1600, 430)
    d.group(24, 8, 1552, 414, "recordings/", "folder", outside=True)
    places = (
        ("data/", "the rows", "table-2"),
        ("_versions/", "one manifest for each version", "files"),
        ("_transactions/", "what each commit meant", "scroll-text"),
        ("_deletions/", "which rows are gone", "trash-2"),
        ("_indices/", "ways to find rows quickly", "search"),
        ("_refs/  and  tree/", "tags, and branches", "tag"),
    )
    for index, (title, sub, name) in enumerate(places):
        d.card(56 + index % 2 * 756, 68 + index // 2 * 114, 732, title, sub, name, strong=index == 1)
    d.save(path)


def _fragments(path: Path) -> None:
    d = Diagram(1600, 356)
    for number, (rows, x) in enumerate(((("1", "2", "3"), 24), (("4", "5"), 816))):
        d.group(x, 8, 760, 340, f"Fragment {number}", "layers")
        d.text(x + 32, 90, "one file: the columns it was written with", 20, color=MUTED)
        d.text(x + 546, 90, "a second file", 20, color=MUTED)
        for column, (name, left, wide) in enumerate(
            (("id", 32, 70), ("station", 110, 120), ("recorded_at", 238, 160), ("audio", 406, 110), ("minute", 546, 182))
        ):
            fill = TINT if column == 4 else NEUTRAL
            _cell(d, (x + left, 108, wide, 48), name, fill=fill, weight=600)
            for row, number_of in enumerate(rows):
                value = (number_of, "pier", "05:00 …", "bytes", "0")[column]
                _cell(d, (x + left, 164 + row * 56, wide, 48), value, color=INK if column == 0 else MUTED)
    d.save(path)


def _manifest(path: Path) -> None:
    d = Diagram(1600, 476)
    d.tall(24, 73, 420, "The manifest", "names every file\nof one version", "file-text", strong=True)
    d.arrow([(444, 176), (680 - GAP, 176)])
    d.arrow([(560, 64), (560, 288)], head=False)
    named = (
        ("The schema", "columns, types and field ids", "type"),
        ("Fragment 0", "its data files, its deletion file", "layers"),
        ("Fragment 1", "its data files", "layers"),
    )
    for index, (title, sub, name) in enumerate(named):
        y = 16 + index * 112
        if index != 1:
            d.arrow([(560, y + 48), (680 - GAP, y + 48)])
        d.card(680, y, 896, title, sub, name)
    d.card(680, 368, 896, "Some other file in data/", "no manifest names it, so no reader sees it", "circle-help", bad=True)
    d.save(path)


def _two_writers(path: Path) -> None:
    steps(
        path,
        {"Writer A": ("workflow", True), "Writer B": ("workflow", True), "S3 store": ("archive", True)},
        [
            ("Writer A", "S3 store", "Puts manifest 2, if nobody has: 200, it is A's"),
            ("Writer B", "S3 store", "Puts manifest 2, if nobody has: 412, it is taken"),
            ("Writer B", "S3 store", "Lists the versions, and reads what A committed"),
            ("Writer B", "Writer B", "Both only added rows, so its own work still holds"),
            ("Writer B", "S3 store", "Puts manifest 3, if nobody has: 200, it is B's"),
        ],
        width=1280,
    )


def _no_database(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 760, 424, "The newest version is a row in a database", "database", outside=True)
    d.card(56, 74, 696, "Catalog's database", "recordings is at file 0002", "database", outside=True)
    d.card(56, 306, 696, "S3 store", "0001, 0002, the data", "archive", outside=True)
    d.arrow([(404, 170), (404, 306 - GAP)], "names the current file")
    d.group(816, 8, 760, 424, "The newest version is a name in the store", "archive")
    d.card(848, 74, 696, "S3 store", "_versions/ holds 1, 2, 3", "archive", strong=True)
    d.card(848, 190, 696, "The current version", "is the highest that exists", "git-commit-horizontal")
    d.card(848, 306, 696, "The next version", "is whoever puts 4 first", "file-check")
    d.save(path)


def _in_place(path: Path) -> None:
    d = Diagram(1600, 400)
    columns = (("rows 1 to 3", "written first"), ("rows 4 and 5", "written second"), ("the live rows", "written by a compaction"))
    d.group(24, 8, 1552, 384, "Which data files a version names", "files")
    for index, (title, sub) in enumerate(columns):
        x = 500 + index * 356
        d.text(x + 165, 74, title, 22, weight=600, middle=True)
        d.text(x + 165, 100, sub, 18, color=MUTED, middle=True)
    for row, (version, what, held) in enumerate((("version 1", "a create", (0,)), ("version 2", "an append", (0, 1)), ("version 7", "a compaction", (2,)))):
        y = 122 + row * 86
        d.text(60, y + 34, version, 24, weight=600)
        d.text(60, y + 60, what, 18, color=MUTED)
        for column in range(3):
            named = column in held
            _cell(d, (500 + column * 356, y, 330, 70), "named" if named else "", fill=TINT if named else PANEL, color=MAGENTA, weight=600)
    d.save(path)


def _deletes(path: Path) -> None:
    d = Diagram(1600, 380)
    d.group(24, 8, 440, 364, "The data file", "table-2")
    d.group(580, 8, 440, 364, "The deletion file", "trash-2")
    d.group(1136, 8, 440, 364, "What a reader gets", "eye")
    for row, (name, gone) in enumerate((("recording 1", False), ("recording 2", True), ("recording 3", False))):
        y = 76 + row * 92
        _cell(d, (56, y, 376, 70), name, size=22)
        _cell(d, (612, y, 376, 70), f"position {row}: gone" if gone else "", fill=TINT if gone else PANEL, size=22, color=MAGENTA, weight=600)
        _cell(d, (1168, y, 376, 70), "" if gone else name, fill=PANEL if gone else "#ffffff", size=22)
    d.arrow([(464, 203), (580 - GAP, 203)])
    d.arrow([(1020, 203), (1136 - GAP, 203)])
    d.save(path)


def _add_a_column(path: Path) -> None:
    d = Diagram(1600, 380)
    for number, (size, y) in enumerate((("13 498 bytes", 8), ("9 402 bytes", 196))):
        d.group(24, y, 1552, 176, f"Fragment {number}", "layers")
        for index, (name, wide) in enumerate((("id", 110), ("station", 180), ("recorded_at", 220), ("audio", 340))):
            x = 56 + (0, 118, 306, 534)[index]
            _cell(d, (x, y + 62, wide, 52), name, fill=NEUTRAL, size=22)
        d.text(493, y + 148, f"{size}, not touched", 20, color=MUTED, middle=True)
        _cell(d, (1090, y + 62, 440, 52), "minute", fill=TINT, size=22, weight=600, color=MAGENTA)
        d.text(1310, y + 148, "207 bytes, new", 20, color=MUTED, middle=True)
        d.arrow([(938, y + 88), (1090 - GAP, y + 88)], "beside")
    d.save(path)


def _row_ids(path: Path) -> None:
    d = Diagram(1600, 450)
    d.group(24, 8, 700, 434, "Before: three fragments", "layers")
    d.group(876, 8, 700, 434, "After: one fragment", "layers")
    rows = (
        ("recording 1", 0, "fragment 0, row 0"),
        ("recording 4", 3, "fragment 1, row 0"),
        ("recording 5", 4, "fragment 1, row 1"),
        ("recording 3", 2, "fragment 2, row 0"),
    )
    for x in (56, 908):
        for text, left in (("the recording", 0), ("where it lies", 210), ("its row id", 460)):
            d.text(x + left + 6, 84, text, 18, color=MUTED)
    for index, (name, row_id, before) in enumerate(rows):
        y = 98 + index * 82
        for x, place in ((56, before), (908, f"fragment 3, row {index}")):
            _cell(d, (x, y, 200, 64), name, size=21)
            _cell(d, (x + 210, y, 240, 64), place, size=21, color=MUTED)
            _cell(d, (x + 460, y, 176, 64), str(row_id), fill=TINT, size=24, weight=600, color=MAGENTA)
    d.arrow([(724, 226), (876 - GAP, 226)], "compact")
    d.save(path)


def _search(path: Path) -> None:
    d = Diagram(1600, 430)
    d.tall(24, 112, 330, "A search", "the ten nearest\nto this sound", "search", outside=True)
    d.arrow([(354, 215), (430, 215)], head=False)
    d.arrow([(430, 104), (430, 326)], head=False)
    d.group(500, 8, 660, 194, "_indices/", "folder")
    d.card(532, 74, 596, "The index", "covers the 2 000 rows it was built on", "waypoints", strong=True)
    d.group(500, 228, 660, 194, "data/", "folder")
    d.card(532, 294, 596, "The newer rows", "500 appended since, read one by one", "table-2")
    d.arrow([(430, 104), (500 - GAP, 104)])
    d.arrow([(430, 326), (500 - GAP, 326)])
    d.arrow([(1160, 104), (1210, 104)], head=False)
    d.arrow([(1160, 326), (1210, 326)], head=False)
    d.arrow([(1210, 104), (1210, 326)], head=False)
    d.arrow([(1210, 215), (1266 - GAP, 215)])
    d.tall(1266, 112, 310, "One answer", "older rows\nand newer", "list-checks")
    d.save(path)


def _blobs(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 560, 424, "The audio of four rows", "music", outside=True)
    d.group(760, 8, 816, 424, "Where Lance puts the bytes", "folder")
    rows = (
        ("4 KB", "a short click", "Inside the data file", "the file is 5 053 bytes in all", "table-2"),
        ("300 KB and 200 KB", "two short clips", "Packed together", "one .blob file of 500 000 bytes", "boxes"),
        ("6 MB", "a long recording", "A file of its own", "one .blob file of 6 000 000 bytes", "file-text"),
    )
    for index, (size, what, place, sub, name) in enumerate(rows):
        y = 70 + index * 118
        d.card(56, y, 496, size, what, "music", outside=True)
        d.arrow([(552, y + 48), (792 - GAP, y + 48)])
        d.card(792, y, 752, place, sub, name)
    d.save(path)


def _tags_and_branches(path: Path) -> None:
    d = Diagram(1600, 470)
    for number in range(1, 6):
        x = 24 + (number - 1) * 250
        _cell(d, (x, 180, 200, 76), f"version {number}", size=24, weight=600)
        if number > 1:
            d.arrow([(x - 50, 218), (x - GAP, 218)])
    d.card(666, 8, 416, "tag: vetted", "a small file that says 4", "tag", strong=True)
    d.arrow([(874, 104), (874, 180 - GAP)])
    d.card(1160, 340, 416, "its version 6", "beneath tree/try-louder/", "git-branch")
    d.card(560, 340, 440, "branch: try-louder", "starts at 5, copies no data", "git-branch", strong=True)
    d.arrow([(1124, 256), (1124, 300), (780, 300), (780, 340 - GAP)])
    d.arrow([(1000, 388), (1160 - GAP, 388)])
    d.save(path)


def _clone(path: Path) -> None:
    d = Diagram(1600, 440)
    d.group(24, 8, 600, 424, "The clone", "copy")
    d.card(56, 82, 536, "One manifest", "1 072 bytes, and no rows", "file-text", strong=True)
    d.card(56, 280, 536, "What it writes from now on", "lies in its own directory", "table-2")
    d.group(976, 8, 600, 424, "The source", "folder")
    d.card(1008, 82, 536, "The data files", "never copied", "table-2")
    d.card(1008, 280, 536, "A tag on version 4", "keeps those files from cleanup", "tag")
    d.arrow([(592, 130), (1008 - GAP, 130)], "reads them there", (800, 130))
    d.arrow([(1276, 280), (1276, 178 + GAP)], "holds")
    d.save(path)


def _mixed_versions(path: Path) -> None:
    d = Diagram(1600, 390)
    d.row(
        12,
        [
            ("A table at 2.2", "every data file is\nwritten that way", "table-2"),
            ("An append at 2.1", "Lance takes it, and\nsets flag 256", "file-text"),
            ("Clean it up", "delete those rows,\nrewrite at 2.2", "brush-cleaning"),
            ("Flag 256 stays", "no operation\nremoves it", "flag"),
        ],
        numbered=True,
    )
    d.card(24, 278, 760, "Two older libraries", "refuse to open the table, for good", "circle-x", bad=True)
    d.card(816, 278, 760, "Sjöbod's catalog", "refuses the append, so step 2 never lands", "shield-check", strong=True)
    d.save(path)


def _files_of(d: Diagram, x: float, w: float, files: Sequence[tuple[str, str]]) -> None:
    for index, (name, what) in enumerate(files):
        y = 178 + index * 74
        _cell(d, (x, y, w, 64), "", fill="#ffffff")
        d.fits(name, 19, 600, w - 24)
        d.text(x + 14, y + 27, name, 19, weight=600)
        d.fits(what, 17, 400, w - 24)
        d.text(x + 14, y + 51, what, 17, color=MUTED)


def _five_versions(path: Path) -> None:
    d = Diagram(1600, 500)
    log = ("_transactions/0-….txn", "a create")
    versions = (
        ("Create", "3 rows", (("data/1011….lance", "13 498 bytes"), log, ("…551614.manifest", "names 1 fragment"))),
        ("Append", "2 more", (("data/1100….lance", "9 402 bytes"), ("_transactions/1-….txn", "an append"), ("…551613.manifest", "names 2 fragments"))),
        ("Delete", "recording 2", (("_deletions/0-2-….arrow", "634 bytes"), ("_transactions/2-….txn", "a delete"), ("…551612.manifest", "names 2 fragments"))),
        (
            "Add a column",
            "minute",
            (
                ("data/0111….lance", "207 bytes"),
                ("data/1011….lance", "207 bytes"),
                ("_transactions/3-….txn", "a merge"),
                ("…551611.manifest", "names 2 fragments"),
            ),
        ),
        (
            "Update",
            "recording 3",
            (
                ("data/1111….lance", "5 377 bytes"),
                ("_deletions/0-4-….arrow", "634 bytes"),
                ("_transactions/4-….txn", "an update"),
                ("…551610.manifest", "names 3 fragments"),
            ),
        ),
    )
    for index, (title, sub, files) in enumerate(versions):
        x = 24 + index * 314
        d.group(x, 8, 296, 484, f"Version {index + 1}")
        d.text(x + 24, 92, title, 27, weight=600)
        d.text(x + 24, 122, sub, 20, color=MUTED)
        d.text(x + 24, 162, "new files", 17, color=MAGENTA, weight=600)
        _files_of(d, x + 14, 268, files)
    d.save(path)


def _limits(path: Path) -> None:
    d = Diagram(1600, 360)
    for index, (title, sub, name) in enumerate(
        (
            ("It signs nobody in", "whoever has the store's key may read and write", "user"),
            ("It does not say who", "a version keeps what was done, not by whom", "circle-help"),
            ("It cannot stop an overwrite", "a store lets a writer replace a data file", "file-text"),
            ("It does not know its clones", "cleaning up a source can break one", "copy"),
            ("It keeps old files", "until something cleans them up", "files"),
            ("It commits one table at a time", "never two in one step", "table-2"),
        )
    ):
        d.card(24 + index % 2 * 788, 8 + index // 2 * 116, 764, title, sub, name, bad=index < 4)
    d.save(path)


def draw(out: Path) -> None:
    """Write the diagrams of the deck into `out`."""
    _directory(out / "03-directory.svg")
    _fragments(out / "03-fragments.svg")
    _manifest(out / "03-manifest.svg")
    _two_writers(out / "03-two-writers.svg")
    _no_database(out / "03-no-database.svg")
    _in_place(out / "03-in-place.svg")
    _deletes(out / "03-deletes.svg")
    _add_a_column(out / "03-add-a-column.svg")
    _row_ids(out / "03-row-ids.svg")
    _search(out / "03-search.svg")
    _blobs(out / "03-blobs.svg")
    _tags_and_branches(out / "03-tags-and-branches.svg")
    _clone(out / "03-clone.svg")
    _mixed_versions(out / "03-mixed-versions.svg")
    _five_versions(out / "03-five-versions.svg")
    _limits(out / "03-limits.svg")
