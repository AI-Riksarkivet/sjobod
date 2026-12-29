"""The drawings of deck 4: the catalog, one door to every table."""

from pathlib import Path

from svgkit import BLUE, FAINT, HAIR, INK, LINE, MAGENTA, MUTED, Scene, Spot, film


FIRST, SECOND, REGISTERED = "77d3b941-…", "1e925284-…", "import/field-day"


def _tag(s: Scene, x: float, y: float, w: float, name: str, *, tone: str = "plain") -> Spot:
    """A name, as a label tied to what it leads to: its string leaves at the right."""
    more = name.count("\n")
    h, tip = 60 + more * 26, 26
    s.path(f"M{x},{y} H{x + w - tip} L{x + w},{y + h / 2} L{x + w - tip},{y + h} H{x} Z", tone)
    ink = FAINT if tone in {"gone", "faint"} else INK
    s.text(x + (w - tip) / 2, y + h / 2 + 7 - more * 13, name, 20, weight=600, color=ink, anchor="middle", room=w - tip - 12)
    return Spot(x, y, w, h)


def _folder(s: Scene, x: float, y: float, w: float, h: float, name: str, *, tone: str = "plain") -> Spot:
    """A table's directory, with the tab it is known by."""
    s.path(
        f"M{x},{y + h} V{y + 8} Q{x},{y} {x + 8},{y} H{x + w * 0.4} L{x + w * 0.4 + 18},{y + 20} H{x + w - 8} Q{x + w},{y + 20} {x + w},{y + 28} V{y + h} Z",
        tone,
    )
    s.text(x + w / 2, y + h - 18, name, 20, weight=600, color=FAINT if tone in {"faint", "gone"} else INK, anchor="middle", room=w - 16)
    return Spot(x, y, w, h)


def _overview() -> Scene:
    s = Scene(460)
    job = s.person(90, 330, "your job", icon="workflow", size=90)
    door = s.box(470, 20, 200, 140, "catalog", icon="door-open", tone="full")
    s.bucket(780, 230, 360, 210)
    for i, n in enumerate((1, 2, 3)):
        s.page(822 + i * 96, 262, 84, 106, str(n), tone="lit" if n == 3 else "plain", size=30)
    s.arrow([(job.centre[0], 285), (90, 90), door.left], "commit", tone="lit", at=(280, 90))
    s.arrow([(door.right[0], 90), (1056, 90), (1056, 262)], "one version", tone="lit", at=(860, 90))
    s.arrow([(135, 330), (795, 330)], "rows")
    return s


def _answer() -> Scene:
    s = Scene(440)
    rows = (
        ("location", "s3://research-2202544f/77d3b941-…", "go here", "folder", "plain"),
        ("storage_options", "aws_session_token, expires_at_millis", "sign with this", "key-round", "plain"),
        ("managed_versioning", "true", "commit through me", "door-open", "lit"),
    )
    for i, (field, value, means, image, tone) in enumerate(rows):
        y = 10 + i * 146
        box = s.box(20, y, 560, 118, field, value, tone=tone)
        s.arrow([box.right, (740, y + 59)], tone=tone)
        s.icon(790, y + 59, image, 62, MAGENTA if tone == "lit" else MUTED)
        s.text(850, y + 68, means, 26, weight=600, color=MAGENTA if tone == "lit" else INK)
    return s


def _find(step: int) -> Scene:
    s = Scene(430)

    def tone(at: int) -> str:
        return "lit" if step == at else "plain" if step > at else "gone"

    name = _tag(s, 5, 137, 235, "research$bronze$\nrecordings")
    place = _folder(s, 320, 60, 260, 240, FIRST, tone=tone(1))
    for i in range(3):
        s.page(338 + i * 78, 122, 68, 86, str(i + 1) if step else "", tone="gone" if step < 1 else "faint" if step > 1 else "plain", size=26)
    ident = s.disk(665, 80, 200, 200, FIRST, "object_uuid", tone=tone(2))
    key = s.box(950, 80, 200, 200, "credential", "for that place", icon="key-round", tone="full" if step == 3 else "gone")
    for i, (a, b) in enumerate(((name, place), (place, ident), (ident, key)), 1):
        s.arrow([(a.x + a.w, 180), (b.x, 180)], tone=tone(i))
    asked = ((450, "__manifest,\na Lance table in the bucket"), (765, "governed_objects,\nin Postgres"), (1050, "OpenFGA,\nthen the store"))
    for i, (x, words) in enumerate(asked, 1):
        if i <= step:
            s.text(x, 350, words, 20, color=INK if i == step else MUTED, weight=600 if i == step else 400, anchor="middle")
    return s


def _same(step: int) -> Scene:
    s = Scene(480)
    s.bucket(330, 210, 800, 260)
    tones = {FIRST: "lit" if step == 1 else "faint", SECOND: {1: "gone", 2: "lit", 3: "plain"}[step]}
    old, new = (_folder(s, x, 240, 290, 190, name, tone=tones[name]) for x, name in ((380, FIRST), (790, SECOND)))
    for folder, sheets in ((old, 3), (new, 0 if step == 1 else 1)):
        for i in range(sheets):
            s.page(folder.x + 24 + i * 62, 290, 54, 70, str(i + 1), tone="faint" if folder is old and step > 1 else "plain", size=22)
    tag = _tag(s, 590, 20, 280, "recordings", tone="lit" if step < 3 else "plain")
    down = 635 if step == 1 else 825
    s.arrow([(down, tag.y + tag.h), (down, 260 if step == 1 else 240)], tone="lit" if step < 3 else "plain")
    bob = s.person(110, 60, "Bob", tone="other", size=84)
    s.arrow([(110, 142), (110, 335), old.left], tone="other")
    s.text(130, 230, "can_read_data", 19, weight=600, color=BLUE)
    if step > 1:
        s.icon(635, 324, "trash-2", 46, MUTED)
    if step == 3:
        s.arrow([(bob.x + bob.w, 50), (590, 50)], "describe", tone="other")
        s.cross(1080, 268, 48)
        s.text(1038, 325, "404", 28, weight=600, anchor="middle")
    return s


def _place() -> Scene:
    s = Scene(460)
    s.zone(20, 10, 1120, 440, "import/", tone="plain")
    s.zone(60, 70, 640, 340, "import/field-day/", tone="lit")
    s.zone(100, 150, 300, 220, "import/field-day/data/", tone="plain")
    s.zone(750, 70, 350, 340, "import/harbour/", tone="plain")
    s.pill(640, 104, "held", tone="full", size=18)
    for i in range(3):
        s.page(430 + i * 86, 215, 74, 94, str(i + 1), tone="lit", size=28)
    for x, y, answer in ((1100, 40, "400"), (250, 270, "400"), (925, 250, "200")):
        refused = answer == "400"
        s.text(x - 34, y + 9, f"register {answer}", 24, weight=600, anchor="end" if y == 40 else "middle", color=INK if refused else MAGENTA)
        (s.cross if refused else s.check)(x if y == 40 else x + 82, y, 44)
    return s


def _rename(step: int) -> Scene:
    s = Scene(480)
    s.bucket(740, 20, 380, 250, FIRST)
    for i, n in enumerate((1, 2, 3)):
        s.page(782 + i * 102, 60, 88, 108, str(n), tone="faint", size=30)
    old = _tag(s, 20, 40, 385, "research$bronze$recordings", tone="plain" if step == 1 else "gone")
    new = _tag(s, 20, 170, 385, "research$bronze$pier_recordings", tone="lit" if step == 3 else "gone")
    if step == 1:
        s.arrow([old.right, (745, 70)])
    if step == 2:
        for tag in (old, new):
            s.cross(tag.x + tag.w + 40, tag.y + 30, 44)
            s.text(tag.x + tag.w + 78, tag.y + 39, "404", 26, weight=600)
    if step == 3:
        s.arrow([new.right, (755, 200)], tone="lit")
    cell = {1: "lit", 2: "plain", 3: "lit"}[step]
    row = [FIRST, "research$bronze$recordings" if step < 3 else "research$bronze$pier_recordings", "rename" if step < 3 else ""]
    s.table(230, 340, [190, 340, 180], [["object_uuid", "name", "owed_step"], row], tones={(1, 2): cell} | ({(1, 1): "lit"} if step == 3 else {}), row_h=52)
    s.disk(50, 332, 140, 120, "Postgres")
    if step == 3:
        s.text(970, 384, "after\n15 minutes", 20, weight=600, color=MAGENTA)
    return s


def _stencil() -> Scene:
    s = Scene(460)
    s.bucket(30, 60, 1100, 390)
    for x, name in ((85, SECOND), (425, FIRST), (765, REGISTERED)):
        lit = name == FIRST
        _folder(s, x, 130, 310, 250, name, tone="lit" if lit else "plain")
        for i in range(3):
            s.page(x + 28 + i * 90, 180, 74, 96, str(i + 1), size=26)
    # The cover's hole runs the other way round, so the fill leaves it open.
    s.path("M20,40 H1140 V455 H20 Z M410,110 V400 H750 V110 Z", "dark", fill="rgba(31,26,28,0.8)")
    s.icon(580, 74, "key-round", 48, "#ffffff")
    return s


def _puts() -> Scene:
    s = Scene(440)
    files = (
        ("data/", "1010….lance", "rows", True),
        ("_versions/", "…613.manifest-\n33b39303…", "a staged version", True),
        ("_versions/", "…613.manifest", "version 2", False),
        ("_refs/tags/", "vetted.json", "a tag", False),
    )
    for i, (where, name, what, may) in enumerate(files):
        x = 20 + i * 290
        s.page(x, 30, 250, 240, name, what, tone="lit" if may else "plain", size=22)
        s.text(x + 18, 66, where, 19, color=MUTED, weight=600)
        (s.check if may else s.cross)(x + 125, 270, 50)
    s.brace(20, 560, 326, "the client may put these", color=MAGENTA)
    s.brace(600, 1140, 326, "only the catalog may", color=INK)
    return s


def _renew(step: int) -> Scene:
    s = Scene(430)

    def at(minute: float) -> float:
        return 60 + minute * 23.5

    spans = ((0, 15), (14, 29), (28, 43))
    for i, (start, end) in enumerate(spans):
        cut = step == 2 and i == 2
        tone = "gone" if cut else "lit" if i == 1 else "faint" if step == 2 else "plain"
        s.box(at(start), 70 + i * 84, (end - start) * 23.5, 60, "" if cut else "credential", icon="" if cut else "key-round", tone=tone, size=20)
    s.line((40, 350), (1120, 350), width=3)
    for minute in (0, 15, 30, 45):
        s.line((at(minute), 342), (at(minute), 358), width=3)
        s.text(at(minute), 390, f"{minute} min", 20, anchor="middle", color=MUTED)
    if step == 2:
        s.line((at(20), 44), (at(20), 350), color=INK, width=3, dashed=True)
        s.text(at(20) + 14, 46, "the right is taken away", 20, weight=600)
        s.cross(at(28), 268, 46)
        s.text(at(28) - 34, 277, "403", 24, weight=600, anchor="end")
    return s


def _classified() -> Scene:
    s = Scene(450)
    s.page(30, 60, 400, 330, "", tone="plain")
    s.text(56, 100, "one data file", 20, weight=600, color=MUTED)
    s.table(66, 130, [150, 170], [["speaker", "name"], ["s-01", "Erin"], ["s-02", "Bob"], ["s-03", "Alice"]], tones={(r, 1): "lit" for r in range(4)}, row_h=48)
    s.pill(301, 356, "personal", tone="full", size=18)
    s.person(1060, 210, "Alice", size=90)
    s.arrow([(430, 100), (690, 100)], "credential", tone="dark")
    s.cross(716, 100, 48)
    s.text(756, 109, "for whole files only", 20, weight=600)
    door = s.box(600, 270, 190, 120, "catalog", icon="door-open", tone="full")
    s.arrow([(430, 330), door.left], "rows", tone="lit")
    s.arrow([(790, 330), (1060, 330), (1060, 292)], "/query", tone="lit")
    return s


def _commit(step: int) -> Scene:
    s = Scene(480)
    s.bucket(330, 220, 800, 245)
    job = s.person(100, 331, "pylance", icon="workflow", tone="lit" if step < 3 else "plain", size=92)
    door = s.box(440, 10, 190, 130, "catalog", icon="door-open", tone="full" if step == 3 else "faint")
    rows = s.page(390, 256, 150, 150, "rows", "data/", tone="lit" if step == 1 else "plain")
    staged = s.page(590, 256, 190, 150, "a version", ".manifest-33b3…", tone={1: "gone", 2: "lit", 3: "plain"}[step])
    s.page(840, 256, 100, 150, "1", tone="faint", size=34)
    two = s.page(970, 256, 100, 150, "2", tone="lit" if step == 3 else "gone", size=34)
    if step == 1:
        s.arrow([job.right, rows.left], tone="lit")
    if step == 2:
        s.arrow([(100, 285), (100, 185), (685, 185), staged.top], tone="lit")
    if step == 3:
        s.arrow([(100, 285), (100, 75), door.left], "version/create", at=(270, 75))
        s.arrow([(630, 75), (1020, 75), two.top], "only if there is no 2", tone="lit", at=(825, 75))
    return s


def _swap(step: int) -> Scene:
    s = Scene(490)
    s.axis(420, {330: "judged", 640: "swapped", 950: "committed"}, start=230)
    s.text(20, 78, "Mallory's\nown file", 22, weight=600)
    s.page(280, 25, 100, 122, "A", tone="faint" if step == 2 else "plain", size=36)
    s.page(590, 25, 100, 122, "B", tone="other", size=36)
    s.line((380, 86), (590, 86))
    if step == 1:
        s.check(380, 147, 40)
        s.arrow([(690, 86), (900, 86)], tone="other")
        s.page(900, 25, 100, 122, "B", tone="dark", size=36)
        s.cross(1000, 147, 46)
        s.text(950, 205, "never judged", 22, weight=600, anchor="middle")
    else:
        s.text(20, 268, "the catalog's\ncopy", 22, weight=600, color=MAGENTA)
        s.page(280, 215, 100, 122, "A", tone="lit", size=36)
        s.check(380, 337, 40)
        s.page(900, 215, 100, 122, "A", tone="lit", size=36)
        s.arrow([(380, 276), (900, 276)], tone="lit")
    return s


def _error() -> Scene:
    s = Scene(440)
    s.page(20, 10, 690, 415, "", tone="plain")
    lines = (
        '"title":    "ConcurrentModificationError"',
        '"status":   409',
        '"code":     14',
        '"detail":   "… Version 4 already exists …"',
        '"instance": "9c3e7d2ee3f4a833…"',
    )
    means = {2: ("the library acts on this", MAGENTA), 3: ("a person reads this", INK), 4: ("the log is found by this", INK)}
    s.front.append('<rect x="44" y="202" width="640" height="50" rx="8" fill="#f8e9ef"/>')
    for i, line in enumerate(lines):
        y = 90 + i * 72
        s.text(60, y, line, 20, mono=True, color=INK if i in means else MUTED)
        if i in means:
            words, color = means[i]
            s.arrow([(710, y - 7), (775, y - 7)], head=False, tone="lit" if i == 2 else "plain")
            s.text(790, y, words, 22, weight=600, color=color)
    return s


def _pod(s: Scene, x: float, w: float, name: str, *, level: float, dead: bool) -> None:
    """A pod with its memory as a tank: `level` is the part that is full."""
    y, h = 50, 370
    s.zone(x, y, w, h, tone="dark" if dead else "plain")
    s.text(x + w / 2, y - 16, name, 24, weight=600, anchor="middle")
    top, right, low = y + h * (1 - level), x + w - 2, y + h - 2
    s.back.append(
        f'<path d="M{x + 2},{top} H{right} V{low - 14} Q{right},{low} {right - 14},{low} H{x + 16} Q{x + 2},{low} {x + 2},{low - 14} Z" fill="{HAIR}"/>'
    )
    if dead:
        s.cross(x + w, y, 60)


def _pods(step: int) -> Scene:
    s = Scene(440)
    small = ("may Bob read?", "describe", "version/create")
    across, first = (118, 620) if step == 1 else (114, 660)
    if step == 1:
        _pod(s, 30, 1080, "catalog", level=0.94, dead=True)
    else:
        _pod(s, 30, 400, "catalog", level=0.25, dead=False)
        _pod(s, 630, 480, "catalog-rows", level=0.94, dead=True)
        s.arrow([(430, 240), (630, 240)], "row requests")
    for i in range(8):
        s.box(first + (i % 4) * (across - 6 if step == 2 else across), 120 + (i // 4) * 140, 96, 110, "insert", tone="plain", size=19)
    for i, words in enumerate(small):
        y = 130 + i * 100
        pill = s.pill(230, y, words, tone="lit", w=230, size=22)
        (s.cross if step == 1 else s.check)(pill.x + pill.w, y - 20, 34)
    return s


def _half() -> Scene:
    s = Scene(420)
    for i, (part, status, does, tone) in enumerate(((0.35, "503", "send it again", "plain"), (1.0, "500", "look first", "lit"))):
        y = 60 + i * 190
        s.text(20, y + 50, "part of\nthe insert" if i == 0 else "all of\nthe insert", 22, weight=600)
        s.front.append(f'<rect x="170" y="{y}" width="{420 * part}" height="100" rx="6" fill="{MAGENTA if tone == "lit" else LINE}"/>')
        s.front.append(f'<rect x="170" y="{y}" width="420" height="100" rx="6" fill="none" stroke="{LINE}" stroke-width="2" stroke-dasharray="7 6"/>')
        s.cross(170 + 420 * part, y + 50, 50)
        s.arrow([(650, y + 50), (760, y + 50)], tone=tone)
        s.text(785, y + 64, status, 40, weight=600, color=MAGENTA if tone == "lit" else INK)
        s.text(890, y + 60, does, 26, weight=600)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("key-round", "A credential cannot\nbe called back"),
        ("files", "A written file can\nbe written over"),
        ("search", "No index\nis built here"),
        ("table-2", "No right to\na single column"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "answer": _answer, "place": _place, "stencil": _stencil, "puts": _puts, "classified": _classified}
    singles |= {"error": _error, "half": _half, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"04-{name}.svg")
    for name, frames, frame in (
        ("find", 3, _find),
        ("same", 3, _same),
        ("rename", 3, _rename),
        ("renew", 2, _renew),
        ("commit", 3, _commit),
        ("swap", 2, _swap),
        ("pods", 2, _pods),
    ):
        film(out, f"04-{name}", frames, frame)
