"""The drawings of deck 9: erasing a person. Their rows are one magenta bar, wherever it still lies."""

from pathlib import Path

from svgkit import BLUE, HAIR, INK, LINE, MAGENTA, MUTED, WHITE, Scene, Spot, film


WHO = "speaker-4071"


def _bars(s: Scene, spot: Spot, held: str, *, top: float = 0.34) -> None:
    """The rows in a file, as three bars. `held` says how the person's lies there: `yes`, `hidden` behind a deletion, or `no`."""
    left, wide = spot.x + spot.w * 0.16, spot.w * 0.68
    step, high = spot.h * (1 - top) / 3.4, spot.h * (1 - top) / 5.4
    for row in range(3):
        y = spot.y + spot.h * top + row * step
        his = row == 1 and held != "no"
        if row == 1 and held == "no":
            continue
        look = f'fill="{MAGENTA if his and held == "yes" else WHITE if his else HAIR}"'
        look += f' stroke="{MAGENTA}" stroke-width="2.5" stroke-dasharray="6 4"' if his and held == "hidden" else ""
        s.front.append(f'<rect x="{left}" y="{y}" width="{wide}" height="{high}" rx="3" {look}/>')


def _file(s: Scene, x: float, y: float, name: str = "", *, held: str = "no", tone: str = "plain", w: float = 110, h: float = 138) -> Spot:
    """A file or a version with rows in it, its name at the top."""
    spot = s.page(x, y, w, h, tone=tone)
    if name:
        s.text(x + 16, y + h * 0.22, name, 22, weight=600, color=MUTED if tone in {"gone", "faint"} else INK)
    if tone != "gone":
        _bars(s, spot, held)
    return spot


def _delete(step: int) -> Scene:
    s = Scene(440)
    s.text(30, 50, "what a query returns", 21, weight=600)
    rows = [["id", "speaker"], ["1", "speaker-1001"], ["2", WHO], ["3", "speaker-1002"]]
    s.table(30, 80, [80, 240], rows, tones={2: "lit" if step == 1 else "gone"}, row_h=58)
    s.text(520, 50, "what lies in the store", 21, weight=600)
    s.bucket(500, 80, 640, 330)
    s.text(655, 380, "written first", 19, color=MUTED, anchor="middle")
    if step < 4:
        _file(s, 580, 130, held="yes", w=150, h=200)
    else:
        s.page(580, 130, 150, 200, tone="gone")
    if step in {2, 3}:
        s.page(765, 200, 110, 130, "skip\nrow 2", tone="plain", size=20)
        s.text(820, 380, "the delete", 19, color=MUTED, anchor="middle")
    if step >= 3:
        _file(s, 915, 130, held="no", w=150, h=200)
        s.text(990, 380, "the rewrite", 19, color=MUTED, anchor="middle")
    return s


def _holds(step: int) -> Scene:
    s = Scene(460)
    xs = (60, 270, 480, 960)
    y = 180
    for x, n in zip(xs, (1, 2, 3, 7), strict=True):
        _file(s, x, y, str(n), held="no" if n == 7 else "yes", w=130, h=160)
    s.line((625, 260), (945, 260), color=HAIR)
    s.text(785, 245, "4, 5 and 6: the job", 19, color=MUTED, anchor="middle")
    s.text(1025, 380, "the newest", 20, anchor="middle", weight=600)
    if step >= 2:
        tag = s.pill(335, 75, "tag reviewed", tone="lit" if step == 2 else "plain", size=19)
        s.arrow([tag.bottom, (335, y)], tone="lit" if step == 2 else "plain")
    if step >= 3:
        branch = s.pill(660, 420, "branch relabel", tone="lit" if step == 3 else "plain", size=19)
        s.arrow([branch.left, (545, 420), (545, y + 160)], tone="lit" if step == 3 else "plain")
    if step == 4:
        clone = s.box(30, 28, 190, 92, "a clone", "its own table", tone="lit")
        s.arrow([(125, clone.y + clone.h), (125, y)], tone="lit")
    return s


def _index() -> Scene:
    s = Scene(420)
    s.text(40, 50, "the table, rewritten", 21, weight=600)
    s.table(40, 80, [80, 240], [["id", "speaker"], ["1", "speaker-1001"], ["3", "speaker-1002"], ["5", "speaker-1003"]], row_h=62)
    s.page(690, 20, 400, 380, tone="plain")
    s.text(725, 75, "_indices/…/page_data.lance", 19, mono=True, color=MUTED)
    s.table(725, 100, [330], [["speaker"], ["speaker-1001"], ["speaker-1002"], ["speaker-1003"], [WHO]], tones={4: "lit"}, row_h=54)
    return s


def _column() -> Scene:
    s = Scene(420)
    cells = [["id", "station", "speaker"], ["1", "pier", "speaker-1001"], ["2", "pier", WHO], ["3", "pier", "speaker-1002"]]
    s.text(30, 50, "what the table has now", 21, weight=600)
    s.table(30, 130, [60, 110, 210], cells, tones={(row, 2): "gone" for row in range(4)}, row_h=58)
    s.text(660, 50, "what its file has", 21, weight=600)
    s.page(640, 80, 500, 316, tone="plain")
    s.table(665, 130, [60, 110, 210], cells, tones={(2, 2): "lit"}, row_h=58)
    return s


def _parties() -> Scene:
    s = Scene(440)
    alice = s.person(110, 105, "Alice, an owner", size=86)
    s.box(420, 30, 220, 150, "catalog", icon="door-open", tone="full")
    job = s.person(530, 340, "your job", icon="workflow", size=86)
    s.bucket(860, 50, 280, 360, "the table's files")
    _file(s, 930, 110, held="yes", w=140, h=190)
    s.arrow([alice.right, (420, 105)], "erase this person")
    s.arrow([job.top, (530, 180)], "verify")
    s.arrow([job.right, (876, 340)], "deletes, rewrites")
    s.arrow([(640, 105), (863, 105)], "reads", tone="lit")
    return s


def _digest() -> Scene:
    s = Scene(400)
    s.table(30, 130, [330], [["speaker = 'speaker-4071'"]], tones={0: "lit"}, row_h=70)
    s.text(195, 240, "sent with each request", 20, color=MUTED, anchor="middle")
    s.arrow([(360, 165), (640, 165)], "SHA-256")
    s.disk(640, 20, 490, 360)
    s.text(885, 110, "sjobod.erasure_obligations", 20, anchor="middle", mono=True, color=MUTED)
    rows = [["predicate_digest", "33f0c13fb29e…"], ["requested_by", "user:dex~alice"], ["deadline", "in 30 days"]]
    s.table(690, 140, [190, 200], rows, tones={0: "lit"}, row_h=60)
    return s


def _byname() -> Scene:
    s = Scene(440)
    for y, call, held in ((20, f"delete(\"speaker = '{WHO}'\")", True), (240, 'delete("_rowid IN (1)")', False)):
        s.text(20, y + 95, call, 20, mono=True)
        s.arrow([(510, y + 88), (640, y + 88)], tone="lit" if held else "plain")
        for x, name in ((660, "transaction"), (900, "manifest")):
            s.page(x, y, 200, 176, tone="plain")
            s.text(x + 22, y + 44, name, 20, weight=600)
            if held:
                s.table(x + 22, y + 85, [150], [[WHO]], tones={0: "lit"}, row_h=48)
            else:
                s.table(x + 22, y + 85, [150], [["_rowid 1"]], tones={0: "faint"}, row_h=48)
    return s


def _asked(step: int) -> Scene:
    s = Scene(420)
    s.text(30, 62, "version 3", 22, weight=600)
    _file(s, 30, 85, held="yes", w=190, h=250)
    s.page(180, 230, 120, 140, "skip\nrow 2", tone="plain", size=20)
    s.shapes.pop()
    questions = ((60, "a query", "count_rows()", "0"), (240, "the catalog's question", "include_deleted_rows=True", "1"))
    for index, (y, who, code, found) in enumerate(questions, 1):
        if index > step:
            continue
        lit = index == step
        s.text(420, y + 40, who, 24, weight=600)
        s.text(420, y + 80, code, 20, mono=True, color=MAGENTA if lit and index == 2 else MUTED)
        s.arrow([(810, y + 50), (930, y + 50)], tone="lit" if lit else "plain")
        s.text(1000, y + 72, found, 68, weight=600, color=MAGENTA if lit else MUTED, anchor="middle")
        s.text(1000, y + 110, "row" if found == "1" else "rows", 20, color=MUTED, anchor="middle")
    return s


def _report() -> Scene:
    s = Scene(420)
    rows = [
        ["surface", "outcome", "what has to happen"],
        ["main", "clean", ""],
        ["compact:main", "failed", "rewrite the files"],
        ["branch:relabel", "failed", "delete the rows there too"],
        ["tag:reviewed", "skipped", "waits for the two above"],
        ["derived:09656c06…", "failed", "record an erasure there too"],
    ]
    s.table(60, 10, [320, 220, 500], rows, tones={(2, 1): "lit", (3, 1): "lit", (4, 1): "lit", (5, 1): "lit"}, row_h=66)
    return s


ROUNDS = (("asked", 4), ("deleted", 4), ("rewritten", 4), ("index\ndropped", 4), ("branch\ndone", 4), ("verified", 0))


def _rounds() -> Scene:
    s = Scene(430)
    for i, (name, count) in enumerate(ROUNDS):
        x = 105 + i * 190
        for n in range(4):
            spot = Spot(x - 32, 20 + n * 72, 64, 60)
            s.path(f"M{spot.x},{spot.y} H{spot.x + 48} L{spot.x + 64},{spot.y + 16} V{spot.y + 60} H{spot.x} Z", "plain" if count else "gone")
            if count:
                s.front.append(f'<rect x="{spot.x + 10}" y="{spot.y + 28}" width="44" height="14" rx="3" fill="{MAGENTA}"/>')
        s.text(x, 345, name, 21, weight=600, anchor="middle", color=INK if count else MAGENTA)
    return s


def _derived(step: int) -> Scene:
    s = Scene(440)
    s.zone(30, 20, 400, 400, "research$bronze")
    s.zone(730, 20, 400, 400, "research$silver")
    _file(s, 155, 80, held="no", w=150, h=170)
    _file(s, 855, 80, held="yes", w=150, h=170)
    s.text(230, 285, "recordings", 22, weight=600, anchor="middle")
    s.text(930, 285, "segments", 22, weight=600, anchor="middle")
    s.arrow([(305, 165), (855, 165)], "one run read and wrote", at=(580, 165))
    left = s.pill(230, 350, "open" if step == 1 else "released", tone="lit" if step == 1 else "full", w=150)
    if step == 1:
        s.pill(930, 350, "no obligation", tone="gone", w=190)
    else:
        right = s.pill(930, 350, "open", tone="lit", w=150)
        s.arrow([right.left, left.right], "follows", tone="lit")
    return s


def _states(step: int) -> Scene:
    s = Scene(450)
    stages = (("open", "deleted, still in the file"), ("released", "complete: false"), ("7 days later", "the tag is deleted"))
    for i, (state, below) in enumerate(stages, 1):
        x = 20 + (i - 1) * 395
        now, coming = i == step, i > step
        s.pill(x + 165, 32, state, tone="lit" if now else "gone" if coming else "plain", w=150)
        s.bucket(x, 170, 330, 210, tone="faint" if coming else "plain")
        if i > 1:
            s.arrow([(x - 152, 32), (x + 90, 32)], tone="lit" if now else "faint" if coming else "plain")
        if coming:
            continue
        s.text(x + 165, 425, below, 20, weight=600, anchor="middle", color=INK if now else MUTED)
        look = "plain" if now else "faint"
        left = _file(s, x + 45, 195, "1" if i == 1 else "3", held="yes" if i == 1 else "hidden", tone=look)
        right = _file(s, x + 180, 195, "3" if i == 1 else "5", held="hidden" if i == 1 else "no", tone=look)
        kept = right if i == 1 else left
        tag = s.pill(kept.top[0], 110, "tag", tone="gone" if i == 3 else "plain", size=18)
        if i < 3:
            s.arrow([tag.bottom, kept.top])
    return s


def _told() -> Scene:
    s = Scene(430)
    s.axis(320, {150: "released", 1000: "7 days later"}, lit=1000)
    event = s.envelope(95, 78, 110)
    s.arrow([(150, 305), event.bottom], tone="lit")
    asked = s.person(400, 114.3, "who asked", size=84)
    s.person(560, 114.3, "each owner", size=84)
    s.arrow([event.right, asked.left], tone="lit")
    for y, name in ((90, "tag reviewed"), (165, "branch relabel")):
        ref = s.pill(1000, y, name, tone="gone", w=200, size=20)
        s.cross(ref.x + ref.w, y, 36)
    s.arrow([(1000, 303), (1000, 190)], tone="dark")
    return s


def _branch() -> Scene:
    s = Scene(400)
    for y, name, kept in ((60, "relabel, before", True), (260, "relabel, after", False)):
        s.text(20, y + 48, name, 22, weight=600)
        for i, n in enumerate((1, 3, 4, 5, 6, 7, 8, 9)):
            own = n > 6
            tone = "faint" if not own else "other" if kept else "gone"
            s.page(260 + i * 112, y, 88, 84, f"row {n}", tone=tone, size=20)
    s.text(873, 32, "written on the branch alone", 20, weight=600, color=BLUE)
    return s


def _late(step: int) -> Scene:
    s = Scene(450)
    s.line((520, 20), (520, 430), color=LINE)
    s.text(535, 38, "the release", 20, weight=600)
    rows = ((130, {240: "a write names\nits input", 760: "the table\nis found"}, "critical alert"), (330, {760: "version 2\nis copied"}, "no alert"))
    for index, (y, moments, end) in enumerate(rows, 1):
        if index > step:
            continue
        _file(s, 726, y - 98, held="yes", tone="plain" if index == step else "faint", w=68, h=76)
        s.axis(y, moments, lit=760 if index == step else None, start=40, end=880)
        s.pill(1010, y, end, tone="gone" if index == 2 else "lit" if index == step else "plain", w=190, size=21)
        if index == 2:
            s.cross(1105, y, 36)
    return s


def _twenty() -> Scene:
    s = Scene(400)
    s.text(40, 40, "old versions that may go", 21, weight=600)
    s.text(1118, 40, "cleanup starts at 20", 21, weight=600, color=MAGENTA, anchor="end")
    for i in range(20):
        x, y = 40 + (i % 10) * 110, 70 + (i // 10) * 160
        spot = Spot(x, y, 88, 116)
        s.path(f"M{x},{y} H{x + 68} L{x + 88},{y + 20} V{y + 116} H{x} Z", "plain" if i == 0 else "gone")
        if i == 0:
            _bars(s, spot, "hidden", top=0.3)
        else:
            s.text(x + 44, y + 68, str(i + 1), 21, color=MUTED, anchor="middle")
    return s


LIMITS = (
    ("copy", "A copy made after\nthe release"),
    ("layers", "Fewer than 20\nold versions"),
    ("clock", "A deadline\nthat has passed"),
    ("send", "An exported file,\na backup"),
    ("circle-help", "A write that did not\nname its input"),
    ("search", "The person under\nanother spelling"),
)


def _limits() -> Scene:
    s = Scene(460)
    for i, (name, words) in enumerate(LIMITS):
        x, y = 390 + (i % 3) * 290, 20 + (i // 3) * 235
        s.icon(x, y + 50, name, 78, MAGENTA if i < 3 else MUTED)
        s.text(x, y + 130, words, 21, weight=600, anchor="middle")
    s.text(20, 78, "The catalog could know,\nand raises no alert", 21, color=MAGENTA, weight=600)
    s.text(20, 313, "The catalog\ncannot know it", 21, color=MUTED, weight=600)
    s.line((20, 228), (1140, 228), color=HAIR)
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"index": _index, "column": _column, "parties": _parties, "digest": _digest, "byname": _byname, "report": _report, "rounds": _rounds}
    singles |= {"told": _told, "branch": _branch, "twenty": _twenty, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"09-{name}.svg")
    for name, frames, frame in (
        ("delete", 4, _delete),
        ("holds", 4, _holds),
        ("asked", 2, _asked),
        ("derived", 2, _derived),
        ("states", 3, _states),
        ("late", 2, _late),
    ):
        film(out, f"09-{name}", frames, frame)
