"""The drawings of deck 7: provenance and events."""

from pathlib import Path

from svgkit import BLUE, INK, MAGENTA, MUTED, WHITE, Scene, Spot, film


def _forged(s: Scene, x: float, y: float, w: float) -> Spot:
    """An event somebody changed: a dark envelope, its flap drawn in white."""
    spot = s.envelope(x, y, w, tone="dark")
    s.front.append(f'<path d="M{x + 3},{y + 2} L{x + w / 2},{y + w * 0.37} L{x + w - 3},{y + 2}" fill="none" stroke="{WHITE}" stroke-width="2"/>')
    return spot


def _records(step: int) -> Scene:
    s = Scene(440)
    middles = (180, 580, 980)
    s.page(110, 20, 140, 172, "7", size=44)
    s.disk(480, 20, 200, 172, "provenance")
    s.envelope(880, 40, 200, tone="plain")
    names = ("in the version", "in the database", "on the bus")
    questions = ("what are the rows?", "what was it made from?", "what is new?")
    for x, name, question in zip(middles, names, questions, strict=True):
        s.text(x, 246, name, 26, weight=600, anchor="middle")
        if step == 1:
            s.pill(x, 330, "run 3a185451…", tone="lit", size=22)
        else:
            s.text(x, 338, question, 26, weight=600, color=MAGENTA, anchor="middle")
    return s


def _together() -> Scene:
    s = Scene(420)
    page = s.page(40, 110, 150, 184, "7", size=46)
    s.zone(330, 30, 480, 344, "one transaction", tone="lit")
    for y, name, row in ((90, "sjobod.provenance", "segments, version 7"), (230, "sjobod.events_owed", "30215af0…@COMPLETE")):
        s.table(390, y, [360], [[name], [row]], row_h=52)
    event = s.envelope(970, 149.3, 160, tone="plain")
    s.arrow([page.right, (330, 202)], "then")
    s.arrow([(810, 202), event.left], "publish")
    return s


def _declared(step: int) -> Scene:
    s = Scene(450)
    door = s.box(20, 30, 150, 116, "catalog", tone=("full", "dark", "faint")[step - 1])
    s.page(38, 240, 114, 140, "2", tone="gone" if step == 1 else "plain", size=36)
    s.text(95, 420, "words", 20, weight=600, anchor="middle")
    s.text(380, 34, "provenance_declared", 20, mono=True)
    s.text(380, 256, "provenance_links", 20, mono=True)
    pair = ["words from notes", "11:08:03.562"]
    s.table(380, 57, [230, 180], [pair], tones={0: "lit" if step == 1 else "plain"}, row_h=62)
    s.table(380, 276, [230, 180], [pair if step == 3 else ["", ""]], tones={0: "lit" if step == 3 else "gone"}, row_h=62)
    s.arrow([door.right, (380, 88)], "first", tone="lit" if step == 1 else "faint")
    erasure = s.box(890, 43, 230, 90, "an erasure", tone="faint" if step == 1 else "plain")
    lineage = s.box(890, 262, 230, 90, "/upstream", tone=("faint", "dark", "lit")[step - 1])
    if step == 1:
        return s
    if step == 2:
        s.arrow([(152, 307), (262, 307)], tone="dark", head=False, dashed=True)
        s.cross(272, 307, 46)
        s.cross(170, 146, 46)
    else:
        s.arrow([(152, 307), (380, 307)], "reconciler", tone="lit")
    s.arrow([(790, 88), (890, 88)])
    s.arrow([(790, 307), (890, 307)], tone="lit" if step == 3 else "faint")
    s.check(erasure.right[0], 133, 40, color=MUTED)
    if step == 2:
        s.cross(lineage.right[0], 352, 40)
    else:
        s.check(lineage.right[0], 352, 40)
    return s


def _one_link() -> Scene:
    s = Scene(450)
    s.text(20, 90, "segments", 24, weight=600)
    for n in range(1, 8):
        s.page(200 + (n - 1) * 134, 20, 98, 120, str(n), tone="faint" if n == 6 else "plain", size=34)
    s.brace(200, 1102, 164, "six of them read recordings", color=INK)
    s.table(330, 290, [220, 220, 220], [["out_table", "in_table", "last_version"], ["segments", "recordings", "7"]], tones={1: "lit"}, row_h=58)
    s.arrow([(651, 214), (651, 290)], tone="lit")
    s.text(20, 354, "provenance_links", 20, mono=True)
    return s


def _walk(step: int) -> Scene:
    s = Scene(460)
    look = (("full", "lit", "gone"), ("faint", "full", "lit"), ("faint", "faint", "full"))[step - 1]
    s.box(20, 100, 230, 120, "words", icon="table-2", tone=look[0])
    segments = s.box(400, 20, 230, 120, "segments", icon="table-2", tone=look[1])
    notes = s.box(400, 190, 230, 120, "notes", icon="table-2", tone=look[1])
    recordings = s.box(780, 20, 230, 120, "recordings" if step > 1 else "?", icon="table-2" if step > 1 else "", tone=look[2])
    first, second = "lit" if step == 1 else "faint", "lit" if step == 2 else "faint"
    s.arrow([(250, 125), (325, 125), (325, 80), segments.left], tone=first)
    s.arrow([(250, 195), (325, 195), (325, 250), notes.left], tone=first)
    if step > 1:
        s.arrow([segments.right, recordings.left], tone=second)
    if step == 3:
        none = s.box(1062, 40, 94, 80, "none", tone="gone")
        s.arrow([recordings.right, none.left], tone="lit")
    asked = ("[words]", "[segments, notes]", "[recordings]")[step - 1]
    s.number(40, 404, step)
    s.code(76, 391, [f"SELECT in_table … WHERE out_table = ANY({asked})"], size=22)
    return s


def _readers(step: int) -> Scene:
    s = Scene(420)
    tone = "lit" if step == 1 else "other"
    who = s.person(60, 150, "Alice" if step == 1 else "Bob", tone=tone, size=88)
    words = s.box(200, 90, 210, 120, "words", icon="table-2")
    recordings = s.box(930, 90, 210, 120, "recordings", icon="table-2", tone=tone)
    s.arrow([who.right, words.left], tone=tone)
    if step == 1:
        segments = s.box(565, 90, 210, 120, "segments", icon="table-2", tone="lit")
        s.arrow([words.right, segments.left], tone="lit")
        s.arrow([segments.right, recordings.left], tone="lit")
        s.text(670, 250, "depth: 1", 21, mono=True, anchor="middle")
        s.text(1035, 250, "depth: 2", 21, mono=True, anchor="middle")
    else:
        s.arrow([words.right, recordings.left], "via_hidden: true", tone="other", dashed=True)
        s.text(1035, 250, "depth: null", 21, mono=True, anchor="middle")
    s.pill(670, 350, "complete: true" if step == 1 else "complete: false", tone="plain" if step == 1 else "other", size=22)
    return s


def _letter(step: int) -> Scene:
    s = Scene(470)
    s.path("M210,200 L490,30 L770,200 Z", "plain")
    s.path("M210,200 V450 H770 V200", "plain")
    signed = "lit" if step == 2 else "plain"
    s.page(260, 14, 460, 290, "", tone=signed)
    s.path("M210,200 L350,300 H630 L770,200 V450 H210 Z", "plain")
    facts = [("run", "30215af0…"), ("author", "dex~alice"), ("inputs", "recordings@2"), ("outputs", "segments@7")]
    if step == 3:
        facts[1] = ("author", "dex~mallory")
        s.path("M276,84 H704 V126 H276 Z", "dark")
    for i, (name, value) in enumerate(facts):
        color = "#ffffff" if step == 3 and i == 1 else INK
        s.text(296, 66 + i * 47, name, 21, color=color if color != INK else MUTED)
        s.text(430, 66 + i * 47, value, 21, color=color, mono=True)
    s.text(490, 350, "id  30215af0…@COMPLETE", 21, anchor="middle", mono=True)
    s.text(490, 396, "subject  table:d3ce9a41…", 21, anchor="middle", mono=True)
    if step == 1:
        s.text(800, 120, "OpenLineage:", 24, weight=600, color=MAGENTA)
        s.text(800, 154, "what a run read\nand wrote", 21)
        s.text(800, 350, "CloudEvents:", 24, weight=600, color=MAGENTA)
        s.text(800, 384, "what this message is", 21)
    if step == 2:
        s.text(800, 120, "signed", 24, weight=600, color=MAGENTA)
        s.text(800, 154, "all of it, but the\nsignature's own value", 21)
        s.text(800, 350, "not signed", 24, weight=600, color=MUTED)
        s.text(800, 384, "do not rely on it", 21, color=MUTED)
    if step == 3:
        mallory = s.person(70, 105, "Mallory", tone="dark", size=88)
        s.arrow([mallory.right, (260, 105)], tone="dark")
        s.text(800, 120, "still the old signature", 24, weight=600)
        s.text(800, 154, "made for dex~alice", 21)
    return s


def _refused() -> Scene:
    s = Scene(430)
    event = _forged(s, 30, 213.9, 170)
    s.text(115, 372, "dex~mallory", 21, mono=True, anchor="middle")
    door = s.box(430, 180, 230, 180, "catalog", "the bytes differ", icon="door-open", tone="full")
    key = s.box(430, 20, 230, 86, "public key", icon="key-round")
    s.arrow([key.bottom, door.top])
    s.arrow([event.right, door.left])
    reader = s.person(1070, 270, "a follower", icon="workflow", size=88)
    s.arrow([door.right, (840, 270)], tone="dark", head=False)
    s.cross(850, 270, 54)
    s.arrow([(880, 270), reader.left], tone="gone", head=False)
    s.text(850, 340, "refused, and counted", 21, weight=600, anchor="middle")
    return s


def _unreadable() -> Scene:
    s = Scene(440)
    for row, (name, sub) in enumerate((("It is false", "a changed event"), ("I cannot check", "no answer from\nthe secret store"))):
        y = 30 + row * 220
        s.text(20, y + 46, name, 26, weight=600, color=MAGENTA if row else INK)
        s.text(20, y + 80, sub, 20, color=MUTED)
        for i in range(4):
            x = 320 + i * 200
            odd = i == 2
            tone = "lit" if odd else "faint" if row and i == 3 else "plain"
            event = _forged(s, x, y, 124) if odd and not row else s.envelope(x, y, 124, tone=tone)
            if odd and row:
                s.front.append(f'<circle cx="{x + 124}" cy="{y + 82}" r="20" fill="{MAGENTA}" stroke="{WHITE}" stroke-width="2.5"/>')
                s.text(x + 124, y + 91, "?", 26, weight=600, color=WHITE, anchor="middle")
            elif odd:
                s.cross(event.right[0], y + 82, 40)
            elif not (row and i == 3):
                s.check(event.right[0], y + 82, 36, color=MUTED)
        x = 682 if row else 1100
        s.line((x, y - 14), (x, y + 106), color=MAGENTA if row else MUTED, width=5)
        s.text(x, y + 136, "the page ends here", 20, weight=600, color=MAGENTA if row else MUTED, anchor="end" if not row else "middle")
    return s


def _rotation(step: int) -> Scene:
    s = Scene(450)
    s.text(10, 78, "signed", 24, weight=600)
    s.text(10, 214, "listed", 24, weight=600)
    changed = 610 if step > 1 else 2000
    for i in range(8):
        x = 170 + i * 118
        s.envelope(x, 44, 84, tone="lit" if x > changed else "other")
    end = 1060 if step == 3 else 1140
    s.box(170, 160, end - 170, 58, "old key", tone="other", size=21)
    s.box(400, 236, 740, 58, "new key", tone="lit", size=21)
    s.line((170, 350), (1140, 350), width=3)
    moments = [(400, "listed"), (620, "signs"), (1060, "a week later")][:step]
    for x, name in moments:
        s.front.append(f'<circle cx="{x}" cy="350" r="10" fill="{MAGENTA if (x, name) == moments[-1] else MUTED}"/>')
        s.text(x, 396, name, 22, weight=600, anchor="middle", color=MAGENTA if (x, name) == moments[-1] else MUTED)
    return s


def _place(s: Scene, x: float, y: float, label: str, *, tone: str = "lit") -> None:
    """The follower's cursor: a bar in the stream, after what was read."""
    color = MAGENTA if tone == "lit" else BLUE
    s.line((x, y - 30), (x, y + 108), color=color, width=5)
    s.text(x, y - 44, label, 22, weight=600, color=color, anchor="middle")


def _bobs_page() -> Scene:
    s = Scene(420)
    bob = s.person(580, 320, "Bob", tone="other", size=88)
    for n in range(1, 12):
        x = 12 + (n - 1) * 100
        mine = n in {1, 2, 5}
        event = s.envelope(x, 80, 76, tone="other" if mine else "faint")
        s.text(x + 38, 164, str(n), 22, weight=600, anchor="middle", color=INK if mine else MUTED)
        if mine:
            s.arrow([(event.bottom[0], 178), (event.bottom[0], 222), *([(580, 222), bob.top] if n == 1 else [])], tone="other", head=n == 1)
    s.text(660, 328, "the other eight name segments", 21, color=MUTED)
    _place(s, 1103, 92, "cursor 11", tone="other")
    return s


def _follow(step: int) -> Scene:
    s = Scene(460)
    y = 80
    for n in range(9, 15):
        x = 40 + (n - 9) * 185
        again = step == 3 and n in {12, 13}
        tone = "faint" if n < 12 else "lit" if n < 14 and step > 1 else "plain"
        s.envelope(x, y, 124, tone=tone)
        s.text(x + 62, y + 118, str(n), 24, weight=600, anchor="middle", color=MUTED if n < 12 else INK)
        if n < 12 or (n < 14 and step > 1):
            s.check(x + 124, y + 82, 36, color=MUTED if n < 12 else MAGENTA)
        if again:
            s.check(x + 92, y + 82, 36)
    _place(s, 565, y, "since=11")
    dead = step == 2
    who = s.person(700, 340, "the follower", icon="workflow", tone="dark" if dead else "lit", size=92)
    s.page(505, 294, 78, 94, "11", tone="lit", size=28)
    s.text(490, 348, "saved", 22, anchor="end", color=MUTED)
    s.arrow([(583, 340), who.left], tone="lit", head=False)
    if dead:
        s.cross(738, 306, 42)
    note = {1: "", 2: "12 and 13 were handled,\nand 13 was never saved", 3: "12 and 13 come twice,\neach with the same id"}[step]
    if note:
        s.text(790, 334, note, 22, weight=600)
    return s


def _reset() -> Scene:
    s = Scene(400)
    for n in range(1, 9):
        x = 20 + (n - 1) * 143
        gone = n < 5
        s.envelope(x, 80, 104, tone="gone" if gone else "lit" if n < 7 else "plain")
        s.text(x + 52, 184, str(n), 24, weight=600, anchor="middle", color=MUTED if gone else INK)
        if n in {3, 4}:
            s.cross(x + 104, 148, 38)
    _place(s, 286, 80, "since=2")
    s.brace(306, 553, 212, "expired, and never read", color=INK)
    s.pill(715, 290, "reset: true", tone="full", size=26)
    s.arrow([(715, 206), (715, 264)], tone="lit", head=False)
    return s


def _late() -> Scene:
    s = Scene(460)
    s.text(10, 104, "seq", 24, weight=600, color=MUTED)
    s.text(10, 366, "version", 24, weight=600, color=MUTED)
    events: dict[int, Spot] = {}
    pages: dict[int, Spot] = {}
    for i, (seq, version) in enumerate(((21, 5), (22, 7), (23, 8), (24, 6))):
        x = 200 + i * 250
        events[version] = s.envelope(x, 60, 110, tone="lit" if version == 6 else "plain")
        s.text(x + 55, 42, str(seq), 24, weight=600, anchor="middle", color=MAGENTA if version == 6 else INK)
    for i, version in enumerate((5, 6, 7, 8)):
        pages[version] = s.page(205 + i * 250, 300, 100, 122, str(version), tone="lit" if version == 6 else "plain", size=34)
    for version, event in events.items():
        s.arrow([event.bottom, pages[version].top], tone="lit" if version == 6 else "plain")
    return s


def _doors() -> Scene:
    s = Scene(460)
    for side, (title, asks) in enumerate((("an account on the bus", "may read the topic?"), ("the feed", "may see this table?"))):
        x = side * 598 + 2
        s.zone(x, 10, 556, 440, title, tone="lit" if side else "")
        s.text(x + 280, 424, asks, 22, weight=600, anchor="middle", color=MAGENTA if side else MUTED)
        for i, name in enumerate(("recordings", "segments", "recordings")):
            y = 78 + i * 108
            s.envelope(x + 30, y, 100, tone="faint" if side and i == 1 else "plain")
            s.text(x + 146, y + 40, name, 21, color=MUTED if side and i == 1 else INK)
            if side and i == 1:
                s.arrow([(x + 270, y + 33), (x + 340, y + 33)], tone="dark", head=False)
                s.cross(x + 350, y + 33, 40)
            elif i == 1:
                s.arrow([(x + 270, y + 33), (x + 438, y + 33)])
            else:
                s.arrow([(x + 270, y + 33), (x + 480, y + 33), (x + 480, 172 if i == 0 else 300)], tone="lit" if side else "plain")
        s.person(x + 480, 219, "Bob", tone="other", size=80)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("table-2", "Tables are linked,\ncolumns are not"),
        ("circle-help", "The inputs are\nyour job's word"),
        ("waypoints", "A link is\nnever taken back"),
        ("send", "Nobody is told:\nyou follow the feed"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"together": _together, "one-link": _one_link, "refused": _refused, "unreadable": _unreadable, "bobs-page": _bobs_page}
    singles |= {"reset": _reset, "late": _late, "doors": _doors, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"07-{name}.svg")
    for name, frames, frame in (
        ("records", 2, _records),
        ("declared", 3, _declared),
        ("walk", 3, _walk),
        ("readers", 2, _readers),
        ("letter", 3, _letter),
        ("rotation", 3, _rotation),
        ("follow", 3, _follow),
    ):
        film(out, f"07-{name}", frames, frame)
