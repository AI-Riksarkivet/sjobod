"""The drawings of deck 8: how a table ages."""

from pathlib import Path

from svgkit import BLUE, HAIR, INK, MAGENTA, MUTED, Scene, bars, film


def _sheet(s: Scene, x: float, y: float, w: float, h: float, tone: str = "plain") -> None:
    """A file too small to carry a name."""
    fold = w * 0.3
    s.path(f"M{x},{y} H{x + w - fold} L{x + w},{y + fold} V{y + h} H{x} Z", tone, width=1.75)


def _overview() -> Scene:
    s = Scene(430)
    you = s.person(100, 145, "your compute", icon="server", tone="plain", size=96)
    s.bucket(360, 40, 440, 230, "recordings")
    for i in range(12):
        _sheet(s, 590 + (i % 4) * 40, 68 + (i // 4) * 46, 30, 37)
    s.page(420, 68, 120, 129)
    broom = s.box(970, 70, 170, 150, "maintenance", icon="brush-cleaning", tone="full", size=21)
    s.arrow([you.right, (365, 145)], "compacts,\nindexes")
    s.arrow([broom.left, (797, 145)], "deletes", tone="lit")
    s.arrow([(1055, 220), (1055, 360), (100, 360), (100, 236)], "the due list", tone="lit")
    return s


def _small() -> Scene:
    s = Scene(450)
    s.page(130, 60, 250, 310, "1 file", size=30)
    for i in range(100):
        _sheet(s, 640 + (i % 10) * 42, 60 + (i // 10) * 32, 22, 24, "lit")
    s.text(255, 420, "200,000 rows", 24, weight=600, anchor="middle")
    s.text(840, 420, "the same rows, in 100 files", 24, weight=600, color=MAGENTA, anchor="middle")
    return s


def _compaction(step: int) -> Scene:
    s = Scene(460)
    s.text(20, 88, "versions", 22, weight=600, color=MUTED)
    s.text(20, 368, "data files", 22, weight=600, color=MUTED)
    shown = {1: ("faint", "lit"), 2: ("faint", "plain"), 3: ("gone", "gone")}
    before, four = shown[step]
    for n in (1, 2, 3, 4):
        s.page(200 + (n - 1) * 130, 20, 96, 116, str(n), tone=four if n == 4 else before, size=32)
    for i, name in enumerate("abcd"):
        file = s.page(200 + i * 130, 310, 96, 100, name, tone={1: "plain", 2: "plain", 3: "gone"}[step], size=26)
        if step < 3:
            s.arrow([(638, 136), file.top], tone="lit" if step == 1 else "plain", head=False)
    if step > 1:
        s.page(720, 20, 96, 116, "5", tone="faint" if step == 2 else "gone", size=32)
        six = s.page(900, 20, 96, 116, "6", tone="lit", size=32)
        whole = s.page(838, 270, 220, 140, "a + b + c + d", tone="lit", size=24)
        s.arrow([six.bottom, whole.top], tone="lit", head=False)
    return s


def _due(step: int) -> Scene:
    s = Scene(480)
    first, second = ("lit", "gone") if step == 1 else ("faint", "lit")
    broom = s.box(20, 40, 200, 140, "maintenance", icon="brush-cleaning", tone="full" if step == 1 else "faint", size=21)
    due = s.page(400, 30, 370, 160, tone="lit")
    s.text(428, 74, "maintenance/due", 22, weight=600)
    s.code(428, 96, ["1 optimize_indices", "2 compact"], size=23)
    s.bucket(330, 300, 440, 160)
    for i in range(24):
        _sheet(s, 376 + (i % 8) * 28, 322 + (i // 8) * 40, 21, 30, "plain" if step == 1 else "faint")
    if step == 2:
        s.page(626, 320, 96, 112, tone="lit")
    s.arrow([(338, 380), (120, 380), (120, 180)], "measures", tone=first, at=(120, 280))
    s.arrow([broom.right, due.left], "writes", tone=first)
    you = s.person(1040, 110, "your job", icon="workflow", tone=second, size=90)
    door = s.box(950, 310, 180, 120, "catalog", icon="door-open", tone="gone" if step == 1 else "full")
    s.arrow([due.right, you.left], "takes", tone=second)
    s.arrow([(1040, 194), door.top], "commits" if step == 2 else "", tone=second, at=(1040, 252) if step == 2 else None)
    s.arrow([door.left, (764, 370)], tone=second)
    return s


def _order() -> Scene:
    s = Scene(440)
    for y, names in ((90, ("optimize_indices", "compact")), (320, ("compact", "optimize_indices"))):
        for i in range(8):
            _sheet(s, 30 + (i % 4) * 42, y - 44 + (i // 4) * 48, 32, 40, "lit" if i > 5 else "plain")
        one, two = s.pill(370, y, names[0], w=230), s.pill(680, y, names[1], w=230)
        s.arrow([(200, y), one.left])
        s.arrow([one.right, two.left])
        s.arrow([two.right, (880, y)])
    s.text(112, 170, "2 not indexed yet", 20, weight=600, color=MAGENTA, anchor="middle")
    s.page(890, 25, 108, 130)
    s.check(998, 155, 38)
    s.page(890, 255, 108, 130)
    s.page(1022, 255, 108, 130, tone="lit")
    s.line((20, 212), (1140, 212), color=HAIR)
    return s


def _lost_row() -> Scene:
    s = Scene(420)
    head, kept = ["recording", "seconds"], [["r-001", "41.2"], ["r-002", "17.9"], ["r-003", "63.0"]]
    s.text(40, 32, "the files it replaces", 21, weight=600, color=MUTED)
    s.table(40, 52, [200, 150], [head, *kept], row_h=56)
    s.text(770, 32, "the file it writes", 21, weight=600, color=MUTED)
    s.table(770, 52, [200, 150], [head, *kept[:2], ["r-003", "63.0"]], tones={3: "gone"}, row_h=56)
    s.arrow([(390, 164), (770, 164)], "Rewrite", tone="lit")
    s.cross(1120, 248, 46)
    s.text(580, 335, "400 commit refused", 25, weight=600, anchor="middle")
    s.code(262, 358, ["they hold 3 row(s) and the fragments it writes 2"], size=22)
    return s


def _conflict(step: int) -> Scene:
    s = Scene(450)
    s.box(60, 20, 760, 74, "Bob's compaction reads a, b, c and d", tone="lit")
    files = [s.page(80 + i * 145, 145, 104, 118, name, size=28, tone="other" if step == 2 and name == "b" else "plain") for i, name in enumerate("abcd")]
    goal = s.page(80 + 4 * 145, 145, 104, 118, "e", tone="other", size=28) if step == 1 else files[1]
    alice = s.person(goal.centre[0], 378, "Alice", tone="other", size=62)
    s.arrow([alice.top, goal.bottom], "appends" if step == 1 else "deletes a row", tone="other")
    s.arrow([(820, 57), (930, 57)], tone="lit" if step == 1 else "dark")
    if step == 1:
        s.check(970, 57, 52)
        s.page(900, 145, 140, 118, "a … d", tone="lit", size=26)
        s.text(970, 310, "commits", 24, weight=600, color=MAGENTA, anchor="middle")
    else:
        s.cross(970, 57, 52)
        s.page(900, 145, 140, 118, "a … d", tone="gone", size=26)
        s.text(970, 310, "Retryable\ncommit conflict", 24, weight=600, anchor="middle")
    return s


def _versions(step: int) -> Scene:
    s = Scene(430)
    pinned = {2: ("tag", "reviewed"), 4: ("git-branch", "relabel")} if step == 2 else {}
    for n in range(1, 10):
        x = 40 + (n - 1) * 122
        kept = n in pinned
        s.page(x, 130, 92, 112, str(n), tone="lit" if kept else "gone" if n < 6 else "plain", size=30)
        if kept:
            image, name = pinned[n]
            s.icon(x + 46, 42, image, 44, MAGENTA)
            s.text(x + 46, 96, name, 21, weight=600, color=MAGENTA, anchor="middle")
    s.line((30, 290), (1130, 290), width=3)
    for x, name in ((638, "7 days ago"), (1108, "now")):
        s.front.append(f'<circle cx="{x}" cy="290" r="{14 if x == 638 and step == 1 else 9}" fill="{MAGENTA if x == 638 and step == 1 else MUTED}"/>')
        s.text(x, 340, name, 23, weight=600, anchor="middle", color=MAGENTA if x == 638 and step == 1 else INK)
    s.text(320, 340, "may go" if step == 1 else "the others may go", 23, weight=600, anchor="middle", color=MAGENTA if step == 1 else MUTED)
    return s


def _reader() -> Scene:
    s = Scene(440)
    s.box(80, 30, 760, 86, "version 8 is the newest", tone="lit")
    s.box(840, 30, 140, 86, "version 9", tone="plain", size=21)
    reader = s.box(700, 160, 420, 86, "reads version 8", "credential: 15 minutes", icon="key-round", tone="lit", size=22)
    s.arrow([(770, 160), (770, 116)], tone="lit")
    s.line((40, 320), (1130, 320), width=3)
    for x, name in ((80, "9 days ago"), (840, "5 min ago"), (980, "")):
        s.front.append(f'<circle cx="{x}" cy="320" r="{14 if not name else 9}" fill="{MUTED if name else MAGENTA}"/>')
        s.text(x, 368, name, 23, weight=600, anchor="start" if x < 100 else "end")
    s.text(980, 368, "now", 23, weight=600, color=MAGENTA, anchor="middle")
    s.line((980, 320), (980, reader.y + reader.h), color=MAGENTA, dashed=True)
    return s


def _twenty() -> Scene:
    s = Scene(400)
    for row, (count, tone, answer) in enumerate(((19, "plain", "0 removed"), (20, "gone", "20 removed"))):
        y = 50 + row * 200
        s.text(20, y + 48, str(count), 40, weight=600, color=INK if row == 0 else MUTED)
        for i in range(count):
            _sheet(s, 110 + i * 42, y, 32, 64, "lit" if row == 0 else tone)
        s.text(1150, y + 42, answer, 24, weight=600, anchor="end", color=MAGENTA if row == 0 else MUTED)
    s.line((20, 185), (1140, 185), color=HAIR)
    return s


def _race(step: int) -> Scene:
    s = Scene(480)
    broom = s.box(40, 20, 190, 130, "cleanup", icon="brush-cleaning", tone="full", size=22)
    alice = s.person(1080, 80, "Alice", tone="faint" if step == 1 else "other", size=84)
    s.bucket(130, 270, 900, 190)
    for n in range(1, 6):
        tone = "plain" if n == 5 else {1: "plain", 2: "plain", 3: "gone", 4: "plain"}[step]
        s.page(208 + (n - 1) * 160, 298, 104, 126, str(n), tone=tone, size=34)
    three = 208 + 2 * 160 + 52
    if step < 4:
        s.page(300, 25, 150, 120, "tags:", "none", tone="lit", size=22)
        s.arrow([broom.right, (300, 85)], tone="lit", head=False)
    if step in {2, 3}:
        tag = s.pill(three, 218, "reviewed", tone="other")
        s.arrow([(alice.left[0], 80), (three + 110, 80), (three + 110, 218), tag.right], tone="other")
        s.arrow([tag.bottom, (three, 298)], tone="other" if step == 2 else "dark")
    if step == 3:
        s.cross(three, 361, 48)
        s.text(870, 150, "in 24 of 60 tries", 24, weight=600, anchor="middle")
    if step == 4:
        hold = s.table(330, 40, [150, 220], [["work", "expires_at"], ["reclaim", "in 15 minutes"]], tones={1: "lit"}, row_h=48)
        s.text(515, 172, "sjobod.history_holds", 20, anchor="middle", color=MUTED)
        s.arrow([broom.right, (hold.x, 85)], tone="lit")
        s.arrow([alice.left, (760, 80)], "tag version 3", tone="other")
        s.cross(738, 80, 46)
        s.text(820, 145, "409, try again", 24, weight=600, anchor="middle")
    return s


def _trash(step: int) -> Scene:
    s = Scene(460)
    name = s.pill(250, 130, "research$bronze$recordings", tone={1: "gone", 2: "lit", 3: "gone"}[step], w=380, size=22)
    s.bucket(660, 40, 440, 190)
    for n in (1, 2, 3):
        s.page(715 + (n - 1) * 118, 66, 92, 112, str(n), tone="lit" if step == 1 else "plain", size=30)
    if step == 2:
        s.arrow([name.right, (668, 130)], "undrop", tone="lit")
    if step == 3:
        s.arrow([name.right, (555, 130)], "undrop", tone="dark", head=False)
        s.cross(565, 130, 46)
        s.text(562, 190, "409", 24, weight=600, anchor="middle")
    s.line((40, 340), (1120, 340), width=3)
    at = {1: 130, 2: 520, 3: 1040}[step]
    for x, words in ((130, "dropped"), (870, "deadline: 7 days")):
        s.front.append(f'<circle cx="{x}" cy="340" r="9" fill="{MUTED}"/>')
        s.text(x, 390, words, 23, weight=600, anchor="middle")
    s.front.append(f'<circle cx="{at}" cy="340" r="15" fill="{MAGENTA}"/>')
    s.text(at, 310, "now", 22, weight=600, color=MAGENTA, anchor="middle")
    return s


def _stray() -> Scene:
    s = Scene(450)
    s.bucket(120, 20, 920, 400)
    three = s.page(385, 45, 110, 120, "3", size=34)
    for i, name in enumerate("abc"):
        file = s.page(220 + i * 165, 255, 110, 120, name, size=28)
        s.arrow([three.bottom, file.top], head=False)
    s.page(830, 255, 110, 120, "d", tone="lit", size=28)
    s.text(885, 215, "no version names it", 21, weight=600, color=MAGENTA, anchor="middle")
    return s


def _alike() -> Scene:
    s = Scene(430)
    for x, dead, words in ((40, True, "it died yesterday"), (620, False, "it commits in a minute")):
        s.zone(x, 20, 500, 380)
        who = s.person(x + 110, 160, "its writer", icon="workflow", tone="dark" if dead else "other", size=92)
        page = s.page(x + 300, 85, 130, 150, "d", tone="lit", size=34)
        s.arrow([who.right, page.left], tone="dark" if dead else "other")
        if dead:
            s.cross(x + 145, 124, 38)
        s.text(x + 250, 345, words, 24, weight=600, anchor="middle", color=INK if dead else BLUE)
    return s


def _age() -> Scene:
    s = Scene(400)
    s.line((60, 260), (1100, 260), width=3)
    kept = s.box(120, 60, 640, 110, "left alone", "a commit may still need it", tone="plain", size=26)
    s.box(760, 60, 330, 110, "may be deleted", tone="full", size=26)
    for x, words in ((120, "d is written"), (760, "7 days")):
        s.front.append(f'<circle cx="{x}" cy="260" r="{15 if x == 760 else 9}" fill="{MAGENTA if x == 760 else MUTED}"/>')
        s.text(x, 312, words, 24, weight=600, anchor="middle", color=MAGENTA if x == 760 else INK)
        s.line((x, kept.y + kept.h), (x, 245), dashed=True)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("list-checks", "Jobs nobody\nruns: no alert"),
        ("files", "Up to 19 old\nversions stay"),
        ("git-branch", "A branch's files\nare not listed"),
        ("trash-2", "Expired trash\nkeeps its bytes"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "small": _small, "order": _order, "lost-row": _lost_row, "reader": _reader, "twenty": _twenty}
    singles |= {"stray": _stray, "alike": _alike, "age": _age, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"08-{name}.svg")
    for name, frames, frame in (
        ("compaction", 3, _compaction),
        ("due", 2, _due),
        ("conflict", 2, _conflict),
        ("versions", 2, _versions),
        ("race", 4, _race),
        ("trash", 3, _trash),
    ):
        film(out, f"08-{name}", frames, frame)
    bars([("1 file", 4, "4 reads"), ("100 files", 303, "303"), ("500 files", 1503, "1,503")], lit=(1,), name_w=170).save(out / "08-reads.svg")
