"""The drawings of deck 12: when things break."""

from collections.abc import Collection, Sequence
from pathlib import Path

from svgkit import BLUE, INK, LINE, MAGENTA, MUTED, NAME, PANEL, TINT, WHITE, Scene, Spot, film


#: Where each part of the map lies. It is the same on every map of the deck.
PARTS = {
    "OpenFGA": (650, 70, "shield-check"),
    "Postgres": (650, 190, ""),
    "object store": (650, 310, ""),
    "token issuer": (930, 70, "fingerprint"),
    "secret store": (930, 190, "lock"),
    "NATS": (930, 310, "radio"),
}
WIDE, HIGH = 200, 100


def _part(s: Scene, name: str, *, dark: bool) -> Spot:
    x, y, image = PARTS[name]
    tone = "dark" if dark else "plain"
    if name == "Postgres":
        spot = s.disk(x, y, WIDE, HIGH, name, tone=tone)
    elif name == "object store":
        low = y + HIGH
        sides = f"M{x},{y} L{x + 14},{low - 12} Q{x + 16},{low} {x + 30},{low}"
        s.path(f"{sides} H{x + 170} Q{x + 184},{low} {x + 186},{low - 12} L{x + 200},{y}", tone)
        s.text(x + 100, y + 58, name, NAME, weight=600, color=WHITE if dark else INK, anchor="middle")
        spot = Spot(x, y, WIDE, HIGH)
    else:
        spot = s.box(x, y, WIDE, HIGH, name, tone=tone, icon=image, size=20)
    if dark:
        s.cross(x + WIDE, y + 4, 40)
    return spot


def _lane(s: Scene, y: float, door: str, answer: str, why: str) -> None:
    """One request: what is asked, the catalog's answer, and what stands under it. An answer that is no 200 is a refusal."""
    passes = answer.startswith("200")
    s.text(20, y + 7, door, 24, weight=600)
    s.arrow([(150, y), (400, y)], tone="lit" if passes else "dark", dashed=not passes)
    s.text(262, y - 18, answer, 32, weight=600, color=MAGENTA if passes else INK, anchor="middle")
    s.text(262, y + 36, why, 20, color=MUTED, anchor="middle")
    if passes:
        s.check(400, y, 38)
    else:
        s.cross(400, y, 38)


def _map(dark: str, read: tuple[str, str], write: tuple[str, str]) -> Scene:
    """The deck's one map: a read and a write, the catalog, and the six parts it leans on. At most one of them is `dark`."""
    s = Scene(450)
    s.zone(625, 10, 250, 425, "asked each time")
    s.zone(905, 10, 250, 425, "held, or can wait")
    s.box(400, 60, 160, 350, "catalog", icon="door-open", tone="full")
    s.arrow([(560, 235), (625, 235)])
    for name in PARTS:
        _part(s, name, dark=name == dark)
    _lane(s, 140, "describe", *read)
    _lane(s, 330, "append", *write)
    return s


MAPS = {
    "whole": ("", ("200", ""), ("200", "")),
    "openfga": ("OpenFGA", ("503", "Retry-After: 5"), ("503", "Retry-After: 5")),
    "postgres": ("Postgres", ("503", "Retry-After: 5"), ("503", "Retry-After: 5")),
    "store": ("object store", ("503", "Retry-After: 5"), ("503", "Retry-After: 5")),
    "bus": ("NATS", ("200", ""), ("200", "its event is owed")),
    "secrets-1": ("secret store", ("200", ""), ("200", "signed with the held key")),
    "secrets-2": ("secret store", ("200", "until the pod is unready"), ("503", "SigningUnavailable")),
    "issuer": ("token issuer", ("200", "checked with held keys"), ("200", "checked with held keys")),
}


def _past_the_catalog() -> Scene:
    s = Scene(450)
    job = s.person(80, 330, "your job", icon="workflow", tone="lit", size=96)
    door = s.box(400, 30, 160, 150, "catalog", icon="door-open", tone="faint")
    s.box(650, 55, 200, 100, "OpenFGA", icon="shield-check", tone="dark", size=20)
    s.cross(850, 59, 40)
    s.disk(930, 55, 200, 100, "Postgres", tone="dark")
    s.cross(1130, 59, 40)
    s.arrow([(80, 282), (80, 105), door.left], tone="dark", dashed=True)
    s.cross(400, 105, 38)
    s.text(236, 84, "503", 28, weight=600, anchor="middle")
    s.bucket(780, 240, 360, 190)
    for i, name in enumerate(("a", "b", "c")):
        s.page(820 + i * 102, 268, 84, 104, name, tone="lit", size=28)
    s.arrow([job.right, (786, 330)], "a credential the catalog gave earlier", tone="lit")
    s.text(456, 366, "valid for 15 minutes", 20, color=MUTED, anchor="middle")
    return s


def _new_key() -> Scene:
    s = Scene(400)
    s.line((60, 210), (1100, 210), width=3)
    answers = (
        (120, "503", "the issuer did not\nanswer", "lit"),
        (420, "401", "not asked again:\nkey unknown", "dark"),
        (640, "401", "", "dark"),
        (980, "503", "asked again", "lit"),
    )
    for x, answer, why, tone in answers:
        s.pill(x, 130, answer, tone=tone, size=28, w=120)
        s.arrow([(x, 158), (x, 205)], tone=tone, head=False)
        s.front.append(f'<circle cx="{x}" cy="210" r="9" fill="{MAGENTA if tone == "lit" else INK}"/>')
        if why:
            s.text(x, 60, why, 20, color=MUTED, anchor="middle")
    s.brace(120, 980, 250, "the issuer is asked for an unknown key once in 30 seconds", color=INK)
    return s


def _how_long() -> Scene:
    s = Scene(450)
    left, top = 290, 34
    for i, name in enumerate(("OpenFGA", "Postgres", "object store")):
        y = top + i * 62
        s.text(left - 24, y + 7, name, 22, weight=600, anchor="end")
        s.cross(left + 14, y, 38)
    s.text(left + 60, top + 69, "at once", 24, weight=600)
    s.line((20, 212), (1140, 212), color="#ddd3d6")
    rows = (("secret store", 420, "6 to 18.5 minutes"), ("token issuer", 640, "until your token runs out"), ("NATS", 830, ""))
    for i, (name, long, until) in enumerate(rows):
        y = 262 + i * 72
        s.text(left - 24, y + 7, name, 22, weight=600, anchor="end")
        s.front.append(f'<rect x="{left}" y="{y - 19}" width="{long if until else 830}" height="38" rx="5" fill="{TINT}" stroke="{MAGENTA}" stroke-width="2"/>')
        s.text(left + 20, y + 7, until or "never: events wait in Postgres", 21, weight=600, backed=True)
        if until:
            s.cross(left + long, y, 38)
    return s


def _silence() -> Scene:
    s = Scene(440)
    rows = (("OpenFGA", 2.3, 19.0), ("Postgres", 0.02, 5.0), ("object store", 0.02, 5.0))
    scale = 800 / 19.0
    for i, (name, closed, silent) in enumerate(rows):
        y = 10 + i * 146
        s.text(230, y + 62, name, 24, weight=600, anchor="end")
        for offset, seconds, words, fill, ink in ((0, closed, "port closed", LINE, MUTED), (50, silent, "silent", MAGENTA, INK)):
            long = max(3, seconds * scale)
            s.back.append(f'<rect x="260" y="{y + offset}" width="{long}" height="42" rx="4" fill="{fill}"/>')
            value = f"{seconds:g} s" if i else f"{seconds:.1f} s" if offset == 0 else f"{seconds:.0f} s"
            inside = long > 300
            s.text(260 + (18 if inside else long + 14), y + offset + 29, f"{value}, {words}", 21, weight=600, color=WHITE if inside else ink, backed=True)
    return s


def _pooled() -> Scene:
    s = Scene(430)
    y, start, scale = 215, 60, 3.35

    def at(seconds: float) -> float:
        return start + seconds * scale

    s.front.append(f'<path d="M{start},{y} H{at(300)}" stroke="{MAGENTA}" stroke-width="16" stroke-linecap="round"/>')
    s.text(at(178), y - 36, "the request waits, on a connection already open", 22, weight=600, color=MAGENTA, anchor="middle")
    s.text(at(30) - 40, 60, "30 s: statement_timeout\nthe silent server would count it", 20, weight=600)
    s.arrow([(at(30), 105), (at(30), y - 22)], tone="dark", head=False)
    s.text(at(60) - 40, 345, "60 s: tcp_user_timeout\nits machine still acknowledges", 20, weight=600)
    s.arrow([(at(60), 318), (at(60), y + 22)], tone="dark", head=False)
    s.cross(at(30), y, 42)
    s.cross(at(60), y, 42)
    s.pill(at(300), y, "503", tone="full", size=26, w=110)
    s.text(at(300) + 52, 282, "300 s: LANCE_REQUEST_DEADLINE_SECONDS\nthe catalog counts it itself", 20, weight=600, color=MAGENTA, anchor="end")
    return s


def _switch(step: int) -> Scene:
    s = Scene(430)
    y = 175
    who = s.person(60, y, "Alice", size=84)
    door = s.box(400, 90, 170, 170, "catalog", icon="door-open", tone="full")
    away = s.box(960, 90, 180, 170, "OpenFGA", icon="shield-check", tone="dark")
    s.cross(1136, 94, 42)
    closed = step == 1
    tone = "lit" if closed else "plain"
    s.arrow([door.right, (690, y)], tone=tone, head=False)
    s.arrow([(830, y), away.left], tone=tone, head=False)
    s.front.append(f'<path d="M690,{y} L{830 if closed else 806},{y if closed else 95}" stroke="{MAGENTA}" stroke-width="7" stroke-linecap="round"/>')
    for x in (690, 830):
        s.front.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{WHITE}" stroke="{MAGENTA}" stroke-width="4"/>')
    s.arrow([(who.right[0], y - 22), (400, y - 22)], "describe")
    s.arrow([(400, y + 26), (who.right[0], y + 26)], tone="dark", dashed=True)
    s.text(250, y + 60, "503 after about 2 s" if closed else "503 after 0.04 s", 22, weight=600, anchor="middle", color=INK if closed else MAGENTA)
    if closed:
        for i in range(5):
            s.cross(660 + i * 50, 300, 38)
        s.text(760, 362, "five calls that failed", 22, weight=600, anchor="middle")
    else:
        s.icon(700, 312, "clock", 44, MAGENTA)
        s.text(735, 321, "15 seconds", 26, weight=600, color=MAGENTA)
    return s


type Span = tuple[float, float, str, str]


def _lanes(s: Scene, lanes: Sequence[tuple[str, Sequence[Span]]], *, start: float, scale: float, top: float = 20, high: float = 56, apart: float = 84) -> None:
    """A row for each actor, its states as boxes from one moment to another."""
    for i, (name, spans) in enumerate(lanes):
        y = top + i * apart
        s.text(start - 24, y + high / 2 + 7, name, 21, weight=600, anchor="end")
        for begins, ends, words, tone in spans:
            s.box(start + begins * scale, y, (ends - begins) * scale, high, words, tone=tone, size=20)


def _circuit_time() -> Scene:
    s = Scene(430)
    start, scale = 230, 36.0
    _lanes(
        s,
        [
            ("OpenFGA", [(0, 17.3, "stopped", "dark"), (17.3, 25, "answers", "plain")]),
            ("the circuit", [(0, 4.9, "closed", "plain"), (4.9, 19.9, "open for 15 s", "lit"), (19.9, 25, "closed", "plain")]),
            ("Alice gets", [(0, 20.1, "503", "dark"), (20.1, 25, "200", "full")]),
        ],
        start=start,
        scale=scale,
        high=64,
        apart=98,
    )
    s.brace(start + 17.3 * scale, start + 20.1 * scale, 306, "2.8 s", color=MAGENTA)
    s.text(start, 342, "0 s", 20, color=MUTED)
    s.text(start + 25 * scale, 342, "25 s", 20, color=MUTED, anchor="end")
    return s


def _seats() -> Scene:
    s = Scene(450)
    s.zone(430, 10, 420, 430, "one rows pod")
    for i in range(8):
        x, y = 505 + (i % 4) * 90, 105 + (i // 4) * 90
        s.front.append(f'<circle cx="{x}" cy="{y}" r="36" fill="{MAGENTA}"/>')
        s.icon(x, y, "workflow", 38, WHITE)
    s.text(640, 268, "8 appends in memory", 21, weight=600, anchor="middle", color=MAGENTA)
    s.front.append(f'<circle cx="110" cy="150" r="42" fill="{WHITE}" stroke="{INK}" stroke-width="2"/>')
    s.icon(110, 150, "workflow", 46, INK)
    s.text(110, 224, "a ninth append", 21, weight=600, anchor="middle")
    s.arrow([(152, 150), (430, 150)], tone="dark", dashed=True)
    s.cross(430, 150, 44)
    s.text(285, 130, "429", 32, weight=600, anchor="middle")
    s.text(285, 186, "Retry-After: 1", 20, color=MUTED, anchor="middle")
    s.front.append(f'<circle cx="110" cy="345" r="42" fill="{WHITE}" stroke="{BLUE}" stroke-width="2"/>')
    s.icon(110, 345, "eye", 46, BLUE)
    s.text(110, 419, "a reader", 21, weight=600, anchor="middle")
    s.arrow([(152, 345), (520, 345)], tone="other")
    s.text(285, 325, "200", 32, weight=600, anchor="middle", color=BLUE)
    s.pill(640, 345, "threads left for reads", tone="other", size=20)
    s.text(885, 98, "or 512 MiB\nof rows", 26, weight=600)
    s.text(885, 176, "whichever is full first", 20, color=MUTED)
    return s


def _deadline() -> Scene:
    s = Scene(430)
    s.front.append(f'<path d="M700,20 V350" stroke="{INK}" stroke-width="2.5" stroke-dasharray="8 7"/>')
    s.text(700, 392, "300 s", 30, weight=600, anchor="middle")
    _lanes(s, [("the caller", [(0, 500, "waits", "plain")]), ("the work", [(0, 880, "", "lit")])], start=200, scale=1, top=60, high=76, apart=150)
    s.pill(795, 98, "503", tone="dark", size=28, w=130)
    s.text(885, 107, "outcome unknown", 22, weight=600)
    s.text(450, 256, "runs", 20, weight=600, anchor="middle")
    s.text(795, 256, "runs on", 20, weight=600, anchor="middle")
    s.cross(900, 248, 44)
    s.text(900, 322, "its change to\nPostgres is refused", 20, weight=600, anchor="middle")
    return s


def _hidden() -> Scene:
    s = Scene(430)
    job = s.person(80, 180, "your job", icon="workflow", size=92)
    door = s.box(370, 100, 160, 160, "catalog", icon="door-open")
    s.arrow([door.left, job.right], tone="dark", dashed=True)
    s.text(248, 160, "503", 30, weight=600, anchor="middle")
    s.bucket(690, 20, 210, 170)
    s.page(740, 38, 110, 124, "version 2", tone="lit", size=20)
    s.check(850, 162, 42)
    s.text(925, 112, "landed", 24, weight=600, color=MAGENTA)
    s.disk(690, 235, 210, 130, "Postgres", "provenance", tone="plain")
    s.cross(690, 300, 42)
    s.text(925, 308, "refused: too late", 24, weight=600)
    s.arrow([(530, 130), (740, 130)], tone="lit")
    s.arrow([(530, 230), (610, 230), (610, 300), (690, 300)], tone="dark", dashed=True)
    return s


def _killed() -> Scene:
    s = Scene(450)
    door = s.box(520, 120, 180, 190, "catalog", icon="door-open", tone="dark")
    s.cross(700, 124, 52)
    s.text(610, 80, "SIGKILL", 26, weight=600, anchor="middle")
    for i in range(4):
        y = 50 + i * 110
        s.person(70, y, "", icon="workflow", size=78)
        s.arrow([(520, 150 + i * 43), (109, y)], tone="dark", dashed=True)
        s.cross(314, (y + 150 + i * 43) / 2, 36)
    s.bucket(880, 100, 250, 230)
    s.page(935, 130, 140, 156, "?", "recordings", tone="lit", size=52)
    s.text(314, 432, "no answer", 24, weight=600, anchor="middle")
    s.arrow([door.right, (935, 215)], dashed=True)
    return s


def _squares(s: Scene, x: float, y: float, count: int, *, lit: Collection[int] = (), gone: bool = False, wide: int = 22) -> None:
    for i in range(count):
        left, top = x + (i % wide) * 32, y + (i // wide) * 34
        tone = "full" if i in lit else "gone" if gone else "plain"
        s.path(f"M{left},{top} h24 v26 h-24 Z", tone, fill=MAGENTA if i in lit else "none" if gone else LINE)


def _counted() -> Scene:
    s = Scene(430)
    s.text(20, 46, "answered 200", 24, weight=600)
    s.text(20, 78, "44 appends", 20, color=MUTED)
    _squares(s, 250, 22, 44)
    s.text(1145, 66, "44 in the table", 24, weight=600, anchor="end")
    s.line((20, 150), (1140, 150), color="#ddd3d6")
    s.text(20, 216, "no answer", 24, weight=600)
    s.text(20, 248, "13 appends", 20, color=MUTED)
    _squares(s, 250, 205, 13, lit=(0, 1), gone=True)
    s.text(1145, 230, "2 in the table", 24, weight=600, anchor="end", color=MAGENTA)
    s.line((20, 320), (1140, 320), color="#ddd3d6")
    s.text(20, 384, "in there twice", 24, weight=600)
    s.text(1145, 384, "0", 24, weight=600, anchor="end")
    return s


def _drain() -> Scene:
    s = Scene(440)
    start, scale = 230, 165.0
    signal = start + 1.5 * scale
    s.front.append(f'<path d="M{signal},50 V395" stroke="{INK}" stroke-width="2.5" stroke-dasharray="8 7"/>')
    s.text(signal, 32, "SIGTERM", 24, weight=600, anchor="middle")
    _lanes(
        s,
        [
            ("an upload", [(0, 4.94, "", "lit")]),
            ("/readyz", [(0, 1.5, "200", "plain"), (1.5, 5.0, "503 shutting_down", "dark")]),
            ("new callers", [(0, 1.5, "let in", "plain"), (1.5, 5.0, "refused", "dark")]),
        ],
        start=start,
        scale=scale,
        top=70,
        high=72,
        apart=104,
    )
    s.text(signal + 3.4 * scale / 2, 114, "goes on, then 200", 22, weight=600, anchor="middle")
    s.check(start + 4.94 * scale, 106, 44)
    s.text(start, 408, "0 s", 20, color=MUTED)
    s.text(start + 5.0 * scale, 408, "5 s", 20, color=MUTED, anchor="end")
    return s


def _night() -> Scene:
    s = Scene(430)
    start, scale, y = 60, 14.0, 230

    def at(minute: float) -> float:
        return start + minute * scale

    s.front.append(f'<path d="M{start},{y} H{at(35)}" stroke="{LINE}" stroke-width="20" stroke-linecap="round"/>')
    s.front.append(f'<path d="M{at(35)},{y} H{at(60)}" stroke="{MAGENTA}" stroke-width="20"/>')
    s.front.append(f'<path d="M{at(60)},{y} H{at(75)}" stroke="{INK}" stroke-width="20" stroke-linecap="round"/>')
    s.text(at(0) - 8, y + 58, "login issued", 21, weight=600)
    for minute in (15, 30):
        s.cross(at(minute), y, 44)
        s.text(at(minute), y + 58, f"{minute} min", 21, weight=600, anchor="middle")
    s.text(at(22.5), y - 44, "renewals fail", 22, weight=600, anchor="middle")
    s.pill(at(35) + 90, 60, "DatabaseCredentialNotRenewed", tone="full", size=21)
    s.arrow([(at(35), 84), (at(35), y - 8)], tone="lit")
    s.text(at(47.5) + 10, y - 40, "25 minutes to act", 24, weight=600, color=MAGENTA, anchor="middle")
    s.text(at(60), y + 58, "60 min", 21, weight=600, anchor="middle")
    s.text(at(60), y + 90, "the login ends", 21, anchor="middle")
    s.text(at(67.5) + 10, y - 40, "503", 26, weight=600, anchor="middle")
    return s


def _chain() -> Scene:
    s = Scene(430)
    y = 115
    operator = s.box(20, 45, 190, 140, "External Secrets", icon="lock", size=20)
    old = s.page(310, 45, 150, 140, "login", "35 min old", size=20)
    rule = s.box(560, 45, 230, 140, "vmalert", "rules.yml", icon="flag", size=20)
    who = s.person(1010, y, "on call", tone="lit", size=110)
    s.arrow([operator.right, old.left], tone="dark", dashed=True)
    s.cross(255, y, 38)
    s.arrow([old.right, rule.left])
    s.arrow([rule.right, (who.left[0], y)], "critical", tone="lit")
    s.back.append(f'<rect x="20" y="290" width="1120" height="90" rx="12" fill="{PANEL}" stroke="{MAGENTA}" stroke-width="2"/>')
    s.arrow([(1010, 210), (1010, 290)], tone="lit")
    s.text(50, 344, "kubectl describe externalsecret sjobod-database-catalog", 25, mono=True)
    return s


def _restore(step: int) -> Scene:
    s = Scene(480)
    s.text(230, 26, "sjobod.commit_authors", 20, weight=600, color=MUTED, anchor="middle")
    s.text(950, 26, "object store", 20, weight=600, color=MUTED, anchor="middle")
    s.bucket(790, 45, 320, 425)
    for i, name in enumerate(("alice", "bob", "alice", "bob", "alice", "bob")):
        y = 58 + i * 66
        late = i > 3
        row, file = not (late and step == 3), not (late and step == 2)
        tone = "lit" if late and step > 1 else "plain"
        s.box(60, y, 340, 50, f"{i + 1}   dex~{name}" if row else "", tone=tone if row else "gone", size=21)
        s.page(880, y, 140, 50, str(i + 1) if file else "", tone=tone if file else "gone", size=22)
        if row and file:
            s.arrow([(400, y + 25), (880, y + 25)], tone="lit" if step == 1 else "faint", head=False)
        else:
            s.cross(880 if row else 400, y + 25, 38)
    if step > 1:
        words = "refuse this pair" if step == 2 else "no author, for good"
        s.text(620, 388, words, 24, weight=600, anchor="middle", color=INK if step == 2 else MAGENTA)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("database", "No drill takes\nPostgres away"),
        ("clock", "A restore to a point\nin time is untried"),
        ("circle-help", "No one has said how\nlong a restore may take"),
        ("users", "Sjöbod itself\nalerts nobody"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 21, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    for name, (dark, read, write) in MAPS.items():
        _map(dark, read, write).save(out / f"12-map-{name}.svg")
    singles = {"past": _past_the_catalog, "new-key": _new_key, "how-long": _how_long, "silence": _silence, "pooled": _pooled}
    singles |= {"circuit-time": _circuit_time, "seats": _seats, "deadline": _deadline, "hidden": _hidden, "killed": _killed}
    singles |= {"counted": _counted, "drain": _drain, "night": _night, "chain": _chain, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"12-{name}.svg")
    film(out, "12-switch", 2, _switch)
    film(out, "12-restore", 3, _restore)
