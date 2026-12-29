"""The drawings of deck 3: Lance, underneath."""

from collections.abc import Collection, Sequence
from pathlib import Path

from svgkit import BLUE, HAIR, INK, MAGENTA, MUTED, WHITE, Scene, Spot, film


# ------------------------------------------------------------ the directory of one table, the stage of the deck

#: What each version names: data files, and deletion files after them.
NAMES = {1: ("a",), 2: ("a", "b"), 3: ("a", "b", "x"), 4: ("a", "b", "c", "y"), 5: ("a", "b", "c", "y"), 6: ("d",)}
#: Each file's left edge, and the rows it holds or skips.
FILES = {
    "a": (120, "r-001\nr-002\nr-003"),
    "b": (270, "r-004\nr-005"),
    "c": (420, "r-003"),
    "d": (570, "r-001\nr-004\nr-005\nr-003"),
    "x": (880, "skip\nr-002"),
    "y": (1015, "skip\nr-002\nr-003"),
}


def _version(n: int) -> float:
    return 210 + (n - 1) * 150


def _stage(
    versions: Collection[int],
    files: str,
    *,
    lit: str = "",
    reads: Sequence[tuple[int, str]] = (),
    gone: Collection[int | str] = (),
    quiet: Collection[int | str] = (),
    tagged: int = 0,
) -> Scene:
    """The table's directory: the sheets in `versions`, the files, those new or in question `lit`, and an arrow for each file a version names."""
    s = Scene(480)
    s.zone(10, 0, 1140, 128, "_versions/")
    s.zone(10, 276, 700, 204, "data/")
    s.zone(740, 276, 410, 204, "_deletions/")

    def tone(which: int | str, *, on: bool) -> str:
        return "gone" if which in gone else "lit" if on else "faint" if which in quiet else "plain"

    sheets = {n: s.page(_version(n), 14, 86, 100, str(n), tone=tone(n, on=any(n == m and look == "lit" for m, look in reads)), size=32) for n in versions}
    stored = {key: s.page(FILES[key][0], 300, 112, 156, FILES[key][1], tone=tone(key, on=key in lit), size=20) for key in files}
    for n, look in reads:
        for i, key in enumerate(NAMES[n]):
            x = sheets[n].x + 86 * (i + 1) / (len(NAMES[n]) + 1)
            s.arrow([(x, 163 if n == tagged else 114), (stored[key].x + 56, 300)], tone=look)
    return s


def _changes(step: int) -> Scene:
    if step == 1:
        s = _stage((1,), "a", lit="a", reads=[(1, "lit")])
        s.number(120, 456, 1)
        s.number(_version(1) + 86, 114, 2)
        return s
    if step == 2:
        return _stage((1, 2), "ab", lit="b", reads=[(1, "faint"), (2, "lit")])
    if step == 3:
        return _stage((1, 2, 3), "abx", lit="x", reads=[(2, "faint"), (3, "lit")])
    if step == 4:
        return _stage((1, 2, 3, 4), "abcxy", lit="cy", reads=[(3, "faint"), (4, "lit")])
    return _stage(range(1, 7), "abcdxy", lit="d", reads=[(4, "faint"), (6, "lit")], quiet=(5,))


def _old() -> Scene:
    return _stage(range(1, 7), "abcdxy", lit="a", reads=[(1, "lit")], quiet=(2, 3, 4, 5, 6, "b", "c", "d", "x", "y"))


def _tag() -> Scene:
    s = _stage((1, 2, 3, 4, 5, 6), "abcdxy", lit="abcy", reads=[(4, "lit"), (6, "faint")], gone=(1, 2, 3, 5, "x"), tagged=4)
    s.pill(_version(4) + 43, 140, "vetted", tone="full")
    return s


# ------------------------------------------------------------------------------------------------ one picture each


def _overview() -> Scene:
    s = Scene(480)
    reader = s.person(66, 215, "a reader", size=88)
    s.zone(190, 0, 960, 480, "recordings.lance/")
    sheet = s.page(240, 105, 190, 220, "version 4", tone="lit", size=28)
    s.arrow([reader.right, sheet.left])
    for i, (rows, skipped) in enumerate((("r-001\nr-002\nr-003", "skip\nr-002\nr-003"), ("r-004\nr-005", ""), ("r-003", ""))):
        y = 14 + i * 155
        s.back.append(f'<rect x="590" y="{y}" width="540" height="142" rx="12" fill="{WHITE}" stroke="{HAIR}" stroke-width="2"/>')
        s.text(1108, y + 78, f"fragment {i}", 21, weight=600, color=MUTED, anchor="end")
        s.page(612, y + 12, 130, 118, rows, size=20)
        s.arrow([(430, 170 + i * 45), (590, y + 71)], tone="lit")
        if skipped:
            s.page(772, y + 12, 130, 118, skipped, size=20)
    return s


def _dead() -> Scene:
    s = Scene(480)
    s.zone(10, 0, 760, 128, "_versions/")
    s.zone(10, 276, 760, 204, "data/")
    for n in (1, 2, 3):
        s.page(_version(n), 14, 86, 100, str(n), tone="gone" if n == 3 else "plain", size=32)
    first, second = (s.page(x, 300, 112, 156, rows, size=20) for x, rows in ((160, "r-001\nr-002\nr-003"), (330, "r-004\nr-005")))
    left = s.page(560, 300, 112, 156, "r-006", tone="lit", size=20)
    s.arrow([(388, 114), first.top])
    s.arrow([(418, 114), second.top])
    job = s.person(970, 190, "", icon="workflow", tone="dark", size=96)
    s.arrow([job.bottom, (970, 378), left.right], tone="lit")
    s.arrow([job.top, (970, 64), (596, 64)], dashed=True, tone="dark", head=False)
    s.cross(596, 64, 44)
    s.text(1040, 198, "killed", 24, weight=600)
    return s


def _names() -> Scene:
    s = Scene(440)
    up = [1, 10, *range(2, 10)]
    for y, order, words, name in (
        (0, up, "named by the number", "10.manifest"),
        (240, sorted(up, reverse=True), "named by 18446744073709551615 minus the number", "18446744073709551605.manifest"),
    ):
        good = y > 0
        s.text(20, y + 26, words, 21, weight=600, color=INK if good else MUTED)
        for i, n in enumerate(order):
            tone = ("lit" if good else "plain") if n == 10 else "faint"
            s.page(20 + i * 113, y + 48, 92, 106, str(n), tone=tone, size=30)
        s.text(20 if good else 133, y + 186, name, 20, mono=True, color=MAGENTA if good else INK)
    return s


def _appends(step: int) -> Scene:
    s = Scene(450)
    s.zone(215, 0, 200, 450, "data/")
    s.zone(740, 0, 400, 450, "_versions/")
    three, four = (790, 160), (970, 160)
    s.page(*three, 110, 130, "3", tone="gone" if step == 1 else "lit", size=36)
    s.page(*four, 110, 130, "4", tone="gone" if step == 1 else "other", size=36)
    for y, who, row, tone in ((110, "Alice", "r-006", "lit"), (340, "Bob", "r-007", "other")):
        person = s.person(80, y, who, tone=tone, size=80)
        s.arrow([person.right, (255, y)], tone=tone)
        s.page(255, y - 65, 120, 130, row, tone=tone, size=22)
    s.text(940, 400, "If-None-Match: *", 21, mono=True, anchor="middle")
    if step == 1:
        for y, tone, end in ((110, "lit", 200), (340, "other", 250)):
            sheet = s.page(500, y - 50, 84, 100, "3", tone=tone, size=30)
            s.arrow([sheet.right, (790, end)], tone=tone)
        return s
    lost = s.page(480, 290, 84, 100, "3", tone="faint", size=30)
    s.cross(lost.x, 390, 36)
    s.text(522, 424, "412", 22, weight=600, anchor="middle")
    again = s.page(610, 290, 84, 100, "4", tone="other", size=30)
    s.arrow([again.right, (1025, 340), (1025, 290)], tone="other")
    return s


def _column(s: Scene, x: float, y: float, rows: Sequence[str], tones: dict[int, str], *, wide: float = 120) -> Spot:
    """A fragment as its rows, one cell each, the first line being its name."""
    return s.table(x, y, [wide], [[row] for row in rows], tones=dict(tones), row_h=46)


def _deletes(step: int) -> Scene:
    s = Scene(450)
    done = step == 2
    _column(s, 500, 30, ("fragment 0", "r-001", "r-002", "r-003"), {1: "gone" if done else "lit", 3: "gone" if done else "other"}, wide=160)
    alice, bob = s.person(80, 105, "Alice", tone="lit", size=80), s.person(1080, 105, "Bob", tone="other", size=80)
    one = s.page(230, 45, 130, 120, "skip\nr-001", tone="faint" if done else "lit", size=21)
    two = s.page(800, 45, 130, 120, "skip\nr-003", tone="faint" if done else "other", size=21)
    s.arrow([alice.right, one.left], tone="lit")
    s.arrow([bob.left, two.right], tone="other")
    if not done:
        s.arrow([one.right, (500, 105)], tone="lit")
        s.arrow([two.bottom, (865, 191), (660, 191)], tone="other")
        s.page(500, 296, 160, 140, "room\nfor one", tone="gone", size=20)
        return s
    both = s.page(500, 296, 160, 140, "skip\nr-001\nr-003", tone="other", size=21)
    s.arrow([one.bottom, (295, 366), both.left], tone="faint")
    s.arrow([two.bottom, (865, 366), both.right], tone="other")
    s.arrow([both.top, (580, 214)], tone="other")
    return s


def _copies(step: int) -> Scene:
    s = Scene(440)
    s.text(20, 26, "the table", 21, weight=600, color=MUTED)
    _column(s, 20, 50, ("fragment 0", "r-001", "r-002", "r-003"), {2: "gone" if step == 2 else "lit"}, wide=170)
    _column(s, 20, 270, ("fragment 1", "r-004", "r-005"), {}, wide=170)
    alice = s.person(400, 80, "Alice", tone="lit", size=80)
    s.arrow([(360, 80), (300, 80), (300, 165), (190, 165)], "delete", tone="lit", at=(300, 122))
    copier = s.box(410, 190, 220, 130, "compaction", icon="copy", tone="other")
    for y in (211, 293):
        s.arrow([(190, y), (410, y)], tone="other")
    s.text(780, 26, "the copy", 21, weight=600, color=BLUE)
    _column(s, 780, 50, ("fragment 2", "r-001", "r-002", "r-003", "r-004", "r-005"), {2: "dark"} if step == 2 else {}, wide=170)
    s.arrow([copier.right, (780, 255)], tone="other")
    if step == 2:
        s.cross(950, 165, 40)
        s.text(985, 158, "still here", 22, weight=600)
        s.check(alice.x + 80, 45, 32)
        s.text(780, 385, "Retryable commit conflict", 22, weight=600)
    return s


def _moves() -> Scene:
    s = Scene(430)
    panels = (
        ("version 1", ((0, ("r-001", "r-002", "r-003"), 2),), "fragment 0, row 2"),
        ("version 4", ((0, ("r-001",), -1), (1, ("r-004", "r-005"), -1), (2, ("r-003",), 0)), "fragment 2, row 0"),
        ("version 6", ((3, ("r-001", "r-004", "r-005", "r-003"), 3),), "fragment 3, row 3"),
    )
    for i, (name, fragments, address) in enumerate(panels):
        left = 150 + i * 345
        s.text(left, 24, name, 21, weight=600, color=MUTED)
        for j, (number, rows, at) in enumerate(fragments):
            _column(s, left + j * 105, 44, (str(number), *rows), {at + 1: "lit"} if at >= 0 else {}, wide=92)
        s.text(left, 322, address, 21, color=INK)
        s.pill(left + 40, 385, "2", tone="full", w=80, size=24)
    s.text(110, 74, "fragment", 21, weight=600, color=MUTED, anchor="end")
    s.text(110, 322, "address", 21, weight=600, color=MUTED, anchor="end")
    s.text(110, 393, "id", 21, weight=600, color=MAGENTA, anchor="end")
    s.line((20, 346), (1140, 346), color=HAIR)
    return s


def _unstable() -> Scene:
    s = Scene(430)
    for y, name, new, tone in ((0, "with stable row ids", "2", "lit"), (225, "without", "8589934593", "dark")):
        good = y == 0
        s.text(20, y + 44, name, 22, weight=600, color=MAGENTA if good else INK)
        note = s.pill(150, y + 110, "a note on row 2", w=260)
        s.table(480, y + 60, [90, 120], [["id", "recording"], ["2", "r-003"]], row_h=50)
        s.table(840, y + 60, [180, 120], [["id", "recording"], [new, "r-003"]], tones={(1, 0): tone}, row_h=50)
        s.text(480, y + 44, "before", 20, color=MUTED)
        s.text(840, y + 44, "after a compaction", 20, color=MUTED)
        s.arrow([(note.x + note.w, y + 110), (480, y + 110)], tone="faint")
        s.arrow([note.bottom, (150, y + 190), (930, y + 190), (930, y + 160)], tone=tone, dashed=not good, head=good)
        if not good:
            s.cross(930, y + 176, 40)
    return s


def _grid() -> Scene:
    s = Scene(450)
    parts = (
        (40, "fragment 0", (("r-001", "pier", "60", "1.0"), ("r-002", "pier", "90", "1.5"), ("r-003", "pier", "30", "0.5"))),
        (290, "fragment 1", (("r-004", "pier", "45", "0.75"), ("r-005", "pier", "120", "2.0"))),
    )
    for y, name, rows in parts:
        s.text(20, y + 74, name, 21, weight=600, color=MUTED)
        s.table(190, y, [170, 150, 150], [["recording", "station", "seconds"], *(row[:3] for row in rows)], row_h=50)
        s.table(740, y, [170], [["minutes"], *([row[3]] for row in rows)], tones=dict.fromkeys(range(len(rows) + 1), "lit"), row_h=50)
        s.text(940, y + 74, "a new file", 22, weight=600, color=MAGENTA)
    s.text(190, 26, "the files already there", 20, color=MUTED)
    return s


def _blobs() -> Scene:
    s = Scene(460)
    s.table(
        20, 70, [140, 130], [["recording", "audio"], ["r-001", "4 KB"], ["r-002", "200 KB"], ["r-003", "300 KB"], ["r-004", "6 MB"]], tones={4: "lit"}, row_h=70
    )
    data = s.page(640, 10, 120, 110, "4 KB", size=24)
    shared = s.page(640, 150, 200, 120, "200 KB\n300 KB", size=24)
    own = s.page(640, 300, 330, 150, "6 MB", tone="lit", size=34)
    s.arrow([(290, 175), (460, 175), (460, 65), data.left])
    s.arrow([(290, 225), (640, 225)])
    s.arrow([(290, 315), (400, 315), (400, 250), (640, 250)])
    s.arrow([(290, 385), (640, 385)], tone="lit")
    for spot, words in ((data, "the data file,\nup to 64 KiB"), (shared, "a .blob it shares,\nup to 4 MiB"), (own, "a .blob\nof its own")):
        s.text(spot.x + spot.w + 24, spot.centre[1] - 4, words, 21, weight=600, color=MAGENTA if spot is own else INK)
    return s


def _index(step: int) -> Scene:
    s = Scene(450)
    asks = s.person(90, 130, "id = 150000", tone="lit", icon="search", size=88)
    index = s.page(330, 55, 170, 150, "id_idx", tone="full" if step == 1 else "plain", size=26)
    s.arrow([asks.right, index.left], tone="lit")
    names = ((620, 200, "200,000 rows"), (860, 110, "20,000"), (1010, 110, "20,000"))
    for i, (x, wide, rows) in enumerate(names):
        whole = i > 0 and step == 2
        if i == 0 or step == 2:
            s.page(x, 40, wide, 200, "", tone="full" if whole else "plain")
            s.text(x + wide / 2, 272, rows, 20, color=MAGENTA if whole else MUTED, weight=600, anchor="middle")
    s.arrow([index.right, (620, 130)], tone="lit")
    s.path("M632,130 H808", "lit", width=9)
    if step == 2:
        s.brace(860, 1120, 292, "read whole", color=MAGENTA)
    s.text(330, 400, "73 KB read" if step == 1 else "5,652 KB read", 40, weight=600)
    return s


def _branch() -> Scene:
    s = Scene(474)
    s.zone(10, 0, 1140, 190, "recordings.lance/")
    s.zone(230, 280, 700, 190, "recordings.lance/tree/try/", tone="lit")
    files = [s.page(x, 24, 112, 142, FILES[key][1], size=20) for key, x in (("a", 330), ("y", 470), ("b", 640), ("c", 810))]
    s.page(980, 24, 112, 142, FILES["d"][1], tone="faint", size=20)
    s.page(370, 338, 90, 108, "4", size=32)
    five = s.page(560, 338, 90, 108, "5", tone="lit", size=32)
    new = s.page(770, 326, 112, 126, "r-006", tone="lit", size=20)
    for i, file in enumerate(files):
        s.arrow([(five.x + 14 + i * 16, five.y), file.bottom], tone="lit")
    s.arrow([five.right, (new.x, 392)], tone="lit")
    return s


def _clone() -> Scene:
    s = Scene(450)
    s.zone(10, 0, 640, 450, "recordings.lance/")
    s.zone(800, 0, 350, 450, "copy.lance/")
    clone = s.page(910, 150, 130, 150, "2", tone="lit", size=40)
    s.page(60, 150, 120, 150, "r-001\nr-002\nr-003\nr-004\nr-005", tone="faint", size=20)
    for y, key in ((50, "a"), (255, "b")):
        old = s.page(420, y, 130, 156, FILES[key][1], tone="gone", size=20)
        s.arrow([(910, 205 if key == "a" else 245), (550, old.centre[1])], tone="lit")
        s.cross(550, old.centre[1], 44)
    s.text(clone.centre[0], 340, "Not found", 24, weight=600, anchor="middle")
    return s


def _flag() -> Scene:
    s = Scene(420)
    panels = (("the table", ("2.2", "2.2"), "2", "plain"), ("one append", ("2.2", "2.2", "2.1"), "258", "lit"), ("compacted", ("2.2",), "258", "lit"))
    for i, (name, files, flags, tone) in enumerate(panels):
        x = 20 + i * 395
        s.zone(x, 0, 330, 270)
        s.text(x + 20, 38, name, 22, weight=600, color=MUTED)
        for j, version in enumerate(files):
            s.page(x + 20 + j * 100, 90, 88, 120, version, tone="lit" if version == "2.1" else "plain", size=26)
        s.pill(x + 165, 340, flags, tone="full" if tone == "lit" else tone, w=130, size=28)
        if i:
            s.arrow([(x - 65, 135), (x, 135)])
    s.text(20, 410, "reader_feature_flags", 20, mono=True, color=MUTED)
    return s


def _lists() -> Scene:
    s = Scene(440)
    left, right, floor = 40, 860, 350
    s.path(f"M{left},{floor} L{right},{floor - 320} V{floor} Z", "lit", layer="back")
    for i in range(1, 12):
        x = left + (right - left) * i / 12
        s.back.append(f'<path d="M{x},{floor} V{floor - 320 * i / 12}" stroke="{WHITE}" stroke-width="3"/>')
    s.path(f"M{left},{floor + 18} H{right} v3 H{left} Z", "dark", width=0)
    s.text(890, 190, "60.9 MB", 40, weight=600, color=MAGENTA)
    s.text(890, 224, "1,001 manifests", 21, color=MUTED)
    s.text(890, 366, "0.57 MB", 28, weight=600)
    s.text(890, 398, "the rows", 21, color=MUTED)
    s.text(left, 410, "the first append", 20, color=MUTED)
    s.text(right, 410, "the thousandth", 20, color=MUTED, anchor="end")
    return s


def _key() -> Scene:
    s = Scene(430)
    s.person(100, 190, "Mallory", icon="key-round", tone="dark", size=110)
    s.bucket(430, 80, 700, 270)
    for n in range(4, 7):
        s.page(490 + (n - 4) * 150, 125, 116, 142, str(n), tone="faint", size=36)
    s.page(940, 125, 116, 142, "7", tone="lit", size=36)
    s.arrow([(155, 190), (300, 190), (300, 30), (998, 30), (998, 125)], tone="dark")
    s.check(1056, 267, 40)
    s.text(410, 60, "a column gone, signed Alice", 22, weight=600)
    return s


def _keep() -> Scene:
    s = Scene(330)
    kept = (
        ("files", "A version is\na list of files"),
        ("git-commit-horizontal", "Writing its name\nis the commit"),
        ("archive", "No row is\nchanged in place"),
        ("fingerprint", "A row keeps its id\nwhen it moves"),
    )
    for i, (name, words) in enumerate(kept):
        x = 145 + i * 290
        s.icon(x, 100, name, 96, MAGENTA)
        s.text(x, 210, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "old": _old, "dead": _dead, "names": _names, "moves": _moves, "unstable": _unstable, "grid": _grid, "blobs": _blobs}
    singles |= {"tag": _tag, "branch": _branch, "clone": _clone, "flag": _flag, "lists": _lists, "key": _key, "keep": _keep}
    for name, scene in singles.items():
        scene().save(out / f"03-{name}.svg")
    for name, frames, frame in (("changes", 5, _changes), ("appends", 2, _appends), ("deletes", 2, _deletes), ("copies", 2, _copies), ("index", 2, _index)):
        film(out, f"03-{name}", frames, frame)
