"""The drawings of deck 11: installed from git."""

import itertools
from pathlib import Path

from svgkit import BLUE, FAINT, HAIR, INK, LINE, MAGENTA, MUTED, TINT, WHITE, Scene, Spot, film


def _span(s: Scene, x1: float, x2: float, y: float, h: float, *, lit: bool = False) -> Spot:
    """A stretch of time, as a bar."""
    s.front.append(f'<rect x="{x1}" y="{y}" width="{x2 - x1}" height="{h}" rx="5" fill="{MAGENTA if lit else LINE}"/>')
    return Spot(x1, y, x2 - x1, h)


def _overview() -> Scene:
    s = Scene(470)
    s.zone(10, 30, 210, 410, "git")
    chart = s.page(45, 85, 140, 140, "the chart", "its values", size=21)
    tenants = s.page(45, 265, 140, 140, "tenants", "and grants", size=21)
    s.box(320, 170, 150, 150, "Argo CD", icon="refresh-cw", tone="full")
    s.zone(570, 30, 580, 410, "the cluster")
    pods = s.zone(600, 70, 530, 140, tone="plain")
    for i, name in enumerate(("console", "maintenance", "catalog")):
        s.box(618 + i * 168, 90, 158, 100, name, size=20)
    grant = s.page(600, 275, 120, 130, "grant")
    operator = s.box(780, 280, 160, 120, "operator", icon="workflow", tone="full")
    s.arrow([chart.right, (270, 155), (270, 220), (320, 220)])
    s.arrow([tenants.right, (270, 335), (270, 270), (320, 270)])
    s.arrow([(470, 220), (520, 220), (520, 140), pods.left], tone="lit")
    s.arrow([(470, 270), (520, 270), (520, 340), grant.left], tone="lit")
    s.arrow([grant.right, operator.left])
    s.arrow([operator.right, (1033, 340), (1033, 190)], tone="lit")
    return s


OURS = (("catalog", "door-open"), ("catalog-rows", "table-2"), ("maintenance", "brush-cleaning"), ("console", "layout-dashboard"))
THEIRS = (
    ("Postgres", "database"),
    ("object store", "archive"),
    ("OpenFGA", "scale"),
    ("NATS\nJetStream", "radio"),
    ("OpenBao", "lock"),
    ("identity\nprovider", "fingerprint"),
    ("Gateway", "globe"),
    ("External\nSecrets", "key-round"),
)


def _areas() -> Scene:
    s = Scene(450)
    s.zone(10, 10, 400, 430, "the chart brings", tone="lit")
    for i, (name, image) in enumerate(OURS):
        s.box(35 + i % 2 * 180, 65 + i // 2 * 180, 165, 160, name, icon=image, tone="lit", size=20)
    s.zone(450, 10, 700, 430, "the platform has")
    for i, (name, image) in enumerate(THEIRS):
        s.box(472 + i % 4 * 166, 65 + i // 4 * 180, 154, 160, name, icon=image, size=20)
    return s


def _refused() -> Scene:
    s = Scene(410)
    values = s.page(10, 60, 430, 200, "")
    s.text(38, 112, "env.yaml", 22, weight=600)
    s.code(38, 145, ["nats:", "  url: nats://nats.internal:4222"], lit=[1], size=20)
    render = s.box(550, 80, 220, 160, "helm template", icon="door-open", tone="dark")
    for y in (55, 175):
        s.box(930, y, 200, 90, "pod", icon="server", tone="gone")
    s.arrow([values.right, render.left], tone="lit")
    s.arrow([render.right, (860, 160)], dashed=True, head=False)
    s.cross(770, 240, 46)
    s.text(660, 330, "nats.url names nats://nats.internal:4222, which is not tls://", 23, weight=600, anchor="middle")
    return s


def _roll(step: int) -> Scene:
    s = Scene(480)
    s.page(15, 20, 270, 165, "", tone="lit" if step == 1 else "faint")
    ink = INK if step == 1 else FAINT
    s.text(38, 68, "lance-rest-catalog", 21, weight=600, color=ink)
    s.text(38, 108, "de94bc066", 20, mono=True, color=FAINT)
    s.front.append(f'<path d="M36,101 H150" stroke="{ink}" stroke-width="2"/>')
    s.text(38, 148, "b8317bebe", 20, mono=True, color=MAGENTA if step == 1 else ink)
    s.zone(360, 10, 785, 460, "the cluster")
    new = s.box(
        410,
        60,
        240,
        120,
        "b8317bebe",
        ("", "new pod, waits", "new pod, may start", "new pod, serves")[step - 1],
        tone=("gone", "lit", "plain", "lit")[step - 1],
    )
    old = s.box(410, 300, 240, 120, "de94bc066", "stopped" if step == 4 else "old pod, serves", tone="gone" if step == 4 else "plain")
    s.disk(890, 170, 200, 150, "Postgres", "0049" if step < 3 else "0050", tone="lit" if step == 3 else "plain")
    asks = s.person(110, 360, "requests", icon="globe", size=80)
    if step < 4:
        s.arrow([asks.right, old.left])
        s.arrow([old.right, (770, 360), (770, 270), (890, 270)])
    else:
        s.arrow([asks.right, (320, 360), (320, 120), new.left], tone="lit")
        s.check(650, 180, 38)
    if step in {2, 4}:
        s.arrow([new.right, (770, 120), (770, 220), (890, 220)], "asks every 2 s" if step == 2 else "", tone="lit", at=(770, 165))
    if step == 3:
        s.box(900, 30, 180, 84, "migration Job", tone="full", size=20)
        s.arrow([(990, 114), (990, 170)], tone="lit")
        s.arrow([new.right, (770, 120), (770, 220), (890, 220)], tone="faint")
    return s


def _rollback() -> Scene:
    s = Scene(440)
    at = {"0032": 330, "0049": 760, "0050": 850, "0051": 940}
    for y, floor, newest, starts in ((110, "0032", "0050", True), (320, "0051", "0051", False)):
        s.line((290, y), (1000, y), width=3)
        x1, wide = at[floor] - 26, at[newest] - at[floor] + 52
        s.front.append(f'<rect x="{x1}" y="{y - 24}" width="{wide}" height="48" rx="24" fill="{TINT}" stroke="{MAGENTA}" stroke-width="2"/>')
        for name, x in at.items():
            if name <= newest:
                s.front.append(f'<circle cx="{x}" cy="{y}" r="8" fill="{MUTED}"/>')
                s.text(x, y + 58, name, 20, weight=600, anchor="middle")
        s.box(at["0049"] - 80, y - 92, 160, 50, "old image", tone="full" if starts else "dark", size=20)
        s.text(20, y - 8, f"schema {newest}\nserves from {floor}", 23, weight=600, color=MAGENTA if starts else INK)
        (s.check if starts else s.cross)(1050, y, 48)
        s.text(1050, y + 58, "it starts" if starts else "it refuses", 20, weight=600, anchor="middle")
    return s


def _by_hand(step: int) -> Scene:
    s = Scene(450)
    said = s.page(90, 150, 290, 210, "")
    live = s.page(780, 150, 290, 210, "", tone="other" if step == 1 else "lit")
    s.text(235, 400, "in git", 22, weight=600, anchor="middle", color=MUTED)
    s.text(925, 400, "in the cluster", 22, weight=600, anchor="middle", color=MUTED)
    for page, value, color in ((said, "960Mi", INK), (live, "4Gi" if step == 1 else "960Mi", BLUE if step == 1 else MAGENTA)):
        s.text(page.x + 34, 212, "sjobod-catalog", 23, weight=600)
        s.text(page.x + 34, 258, "limits.memory", 21, mono=True, color=MUTED)
        s.text(page.x + 34, 314, value, 32, weight=600, color=color)
    s.person(700, 52, "", tone="other" if step == 1 else "faint", size=80)
    s.text(645, 60, "Bob", 22, weight=600, anchor="end", color=INK if step == 1 else FAINT)
    s.arrow([(740, 52), (925, 52), (925, 150)], "kubectl edit", tone="other" if step == 1 else "faint")
    if step == 2:
        argo = s.box(500, 185, 160, 140, "Argo CD", icon="refresh-cw", tone="full")
        s.arrow([said.right, argo.left], tone="lit")
        s.arrow([argo.right, live.left], tone="lit")
    return s


def _grant(step: int) -> Scene:
    s = Scene(430)
    deleting = step == 3
    file = s.page(10, 135, 120, 140, "in git", tone="gone" if deleting else "lit" if step == 1 else "faint", size=20)
    resource = s.page(245, 105, 250, 200, "", tone="lit" if step != 2 else "plain")
    s.text(268, 152, "LakehouseGrant", 21, weight=600)
    s.code(268, 178, ["path: [silver]", "relation: writer", "principal: …"], size=18)
    operator = s.box(595, 135, 145, 140, "operator", icon="workflow", tone="full" if step > 1 else "faint", size=21)
    catalog = s.box(810, 135, 135, 140, "catalog", icon="door-open", tone="plain" if step > 1 else "faint", size=21)
    tuple_tone = "lit" if step == 2 else "gone"
    row = s.box(1015, 105, 138, 200, "split-\nrecordings", "writer\nsilver", tone=tuple_tone, size=20)
    s.text(row.bottom[0], 345, "the tuple", 20, weight=600, anchor="middle", color=MUTED)
    if not deleting:
        s.arrow([file.right, resource.left], "Argo CD", tone="lit" if step == 1 else "faint")
    if step == 2:
        s.arrow([resource.right, operator.left], tone="lit")
        s.arrow([operator.right, catalog.left], tone="lit")
        s.arrow([catalog.right, row.left], tone="lit")
    if deleting:
        s.arrow([operator.right, catalog.left], tone="lit")
        s.arrow([catalog.right, row.left], tone="lit")
        s.arrow([operator.left, resource.right], tone="lit")
        s.number(777, 170, 1)
        s.number(545, 170, 2)
        s.cross(1015, 305, 42)
        s.text(370, 345, "held by sjobod.dev/grant", 20, weight=600, anchor="middle", color=MAGENTA)
        s.text(370, 373, "until the tuple is gone", 20, anchor="middle", color=MUTED)
    return s


def _recheck() -> Scene:
    s = Scene(420)
    s.text(20, 88, "the tuple", 22, weight=600)
    s.text(20, 337, "the operator", 22, weight=600)
    _span(s, 230, 560, 60, 44)
    _span(s, 880, 1130, 60, 44, lit=True)
    s.path("M560,60 H880 V104 H560 Z", "gone")
    s.text(720, 89, "the job may not write", 20, anchor="middle", color=MUTED)
    alice = s.person(560, 215, "Alice revokes", tone="other", size=60)
    s.arrow([alice.top, (560, 104)], tone="other")
    s.line((230, 330), (1130, 330), width=3)
    for x in (260, 880):
        s.front.append(f'<circle cx="{x}" cy="330" r="{9 if x == 260 else 14}" fill="{MUTED if x == 260 else MAGENTA}"/>')
        s.text(x, 380, "recheck", 21, weight=600, anchor="middle", color=INK if x == 260 else MAGENTA)
    s.arrow([(880, 316), (880, 104)], "makes it again", tone="lit", at=(880, 215))
    s.text(570, 380, "5 to 6 minutes", 21, anchor="middle", color=MUTED)
    return s


def _kept() -> Scene:
    s = Scene(450)
    for y, kind, after in ((20, "LakehouseGrant", "the tuple goes"), (240, "LakehouseWarehouse", "the tables stay")):
        s.page(40, y, 270, 180, kind, "deleted from git", tone="gone", size=22)
        s.arrow([(310, y + 90), (520, y + 90)], tone="lit" if y > 100 else "plain")
        s.text(900, y + 98, after, 26, weight=600, color=MAGENTA if y > 100 else INK)
    s.box(560, 55, 260, 110, "writer", "split-recordings", tone="gone")
    s.cross(820, 165, 42)
    s.bucket(550, 240, 290, 180)
    for i in range(3):
        s.page(580 + i * 80, 265, 70, 90, str(i + 1), tone="lit", size=26)
    s.text(695, 398, "research", 20, weight=600, anchor="middle", color=MUTED)
    return s


def _scope() -> Scene:
    s = Scene(430)
    s.zone(20, 20, 330, 390, "team-audio")
    good = s.page(70, 75, 230, 135, "audio-notes", "LakehouseProject", tone="lit", size=22)
    bad = s.page(70, 245, 230, 135, "research", "LakehouseProject", size=22)
    s.box(560, 60, 250, 310, "operator", "", icon="workflow", tone="plain")
    s.text(685, 290, "team-audio:\naudio-*", 21, mono=True, anchor="middle", color=MAGENTA)
    catalog = s.box(970, 67.5, 170, 150, "catalog", icon="door-open", tone="full")
    s.arrow([good.right, (560, 142.5)], tone="lit")
    s.arrow([(810, 142.5), catalog.left], tone="lit")
    s.arrow([bad.right, (560, 312.5)], tone="dark")
    s.cross(560, 312.5, 46)
    s.text(845, 308, "NotAllowed", 24, weight=600)
    s.text(845, 338, "no request is sent", 20, color=MUTED)
    return s


def _token() -> Scene:
    s = Scene(430)
    kube = s.box(20, 130, 190, 150, "Kubernetes", icon="boxes")
    s.zone(335, 20, 805, 390, "the pod sjobod-catalog")
    s.page(370, 75, 740, 300, "", tone="plain")
    s.arrow([kube.right, (370, 205)], "signs it", tone="lit")
    rows = (
        ("sub", "…:lakehouse:sjobod-sa-catalog", "who it is"),
        ("aud", "sjobod-openbao", "for one service"),
        ("exp", "iat + 600", "for ten minutes"),
    )
    for i, (claim, value, means) in enumerate(rows):
        y = 145 + i * 82
        s.text(400, y, claim, 22, mono=True, color=MUTED)
        s.text(465, y, value, 22, mono=True)
        s.text(905, y, means, 22, weight=600, color=MAGENTA)
    return s


DOORS = (
    ("OpenBao", "lock", "sjobod-openbao", "a login, 15 min"),
    ("object store", "archive", "sjobod-object-store", "a session, 1 hour"),
    ("OpenFGA", "scale", "sjobod-openfga", "the answer"),
    ("the bus", "radio", "sjobod-bus", "a session, 5 min"),
)


def _doors(step: int) -> Scene:
    s = Scene(480)
    s.box(470, 20, 220, 440, "catalog", "sjobod-sa-catalog", icon="door-open", tone="full")
    for i, (name, image, audience, answer) in enumerate(DOORS, 1):
        left, y = i % 2 == 1, 40 + (i - 1) // 2 * 230
        tone = "lit" if i == step else "faint"
        s.box(10 if left else 950, y, 200, 170, name, icon=image, tone=tone)
        if i > step:
            continue
        near, far = (470, 210) if left else (690, 950)
        s.arrow([(near, y + 60), (far, y + 60)], audience if i == step else "", tone=tone)
        s.arrow([(far, y + 125), (near, y + 125)], answer if i == step else "", tone=tone)
    return s


def _stolen() -> Scene:
    s = Scene(430)
    s.person(80, 180, "Mallory", tone="dark", size=90)
    s.page(170, 115, 200, 130, "token", "aud: sjobod-bus", tone="plain")
    for i, (name, image) in enumerate((("the bus", "radio"), ("OpenBao", "lock"), ("object store", "archive"), ("OpenFGA", "scale"))):
        x = 440 + i * 183
        s.box(x, 95, 165, 170, name, icon=image, tone="plain" if i else "faint", size=21)
        if i:
            s.cross(x + 82, 265, 44)
    s.arrow([(370, 180), (440, 180)], tone="dark")
    s.text(522, 325, "works, for\n10 min at most", 20, weight=600, anchor="middle", color=MUTED)
    s.brace(630, 1148, 320, "another audience: refused", color=INK)
    return s


LOGINS = (
    ("the bus", 300, 270, "5 min"),
    ("a pod's token", 600, 0, "10 min"),
    ("OpenBao", 900, 450, "15 min"),
    ("the object store", 3600, 1800, "1 hour"),
    ("Postgres", 3600, 900, "1 hour"),
)


def _ends() -> Scene:
    s = Scene(450)
    left, scale = 260, 0.215
    for i, (name, ends, renewed, says) in enumerate(LOGINS):
        y = 50 + i * 80
        s.text(left - 24, y + 25, name, 22, weight=600, anchor="end")
        bar = _span(s, left, left + ends * scale, y, 36)
        s.text(bar.x + bar.w + 26, y + 25, says, 21, color=MUTED)
        if renewed:
            x = left + renewed * scale
            s.front.append(f'<circle cx="{x}" cy="{y + 18}" r="15" fill="{MAGENTA}" stroke="{WHITE}" stroke-width="3"/>')
    s.text(left + 1800 * scale, 280, "the next one is made", 20, weight=600, anchor="middle", color=MAGENTA)
    return s


def _database() -> Scene:
    s = Scene(440)
    bao = s.box(20, 210, 170, 150, "OpenBao", icon="lock", tone="full")
    eso = s.box(290, 210, 170, 150, "External\nSecrets", icon="refresh-cw")
    secret = s.page(560, 210, 140, 150, "Secret", "a file")
    pod = s.box(800, 210, 140, 150, "catalog", icon="door-open")
    base = s.disk(1015, 210, 135, 150, "Postgres")
    s.arrow([bao.top, (105, 90), (base.top[0], 90), base.top], "CREATE ROLE … VALID UNTIL in one hour", tone="lit")
    for a, b in itertools.pairwise((bao, eso, secret, pod, base)):
        s.arrow([a.right, b.left])
    s.text(240, 405, "every 15 minutes", 20, weight=600, anchor="middle", color=MUTED)
    return s


def _network(step: int) -> Scene:
    s = Scene(490)
    lines = step == 2
    s.box(10, 165, 150, 150, "Gateway", icon="globe")
    s.zone(260, 10, 530, 470, "the release")
    console = s.box(290, 60, 190, 90, "console", tone="lit" if lines else "plain", size=20)
    catalog = s.box(290, 210, 190, 90, "catalog", size=20)
    rows = s.box(590, 210, 170, 90, "catalog-rows", size=20)
    worker = s.box(290, 365, 190, 90, "maintenance", size=20)
    fga = s.box(950, 60, 200, 90, "OpenFGA", size=20)
    s.box(950, 300, 200, 155, "Postgres\nobject store\nOpenBao\nthe bus", size=20)
    if lines:
        s.arrow([(160, 215), (210, 215), (210, 105), console.left])
        s.arrow([(160, 255), catalog.left])
        s.arrow([catalog.right, rows.left])
        s.arrow([worker.top, catalog.bottom])
        s.arrow([(480, 225), (535, 225), (535, 105), fga.left])
        s.arrow([rows.right, (870, 255), (870, 335), (950, 335)])
        s.arrow([(700, 210), (700, 125), (950, 125)])
        s.arrow([worker.right, (950, 410)])
        s.arrow([(480, 285), (535, 285), (535, 370), (950, 370)])
    return s


def _stop() -> Scene:
    s = Scene(430)
    at = {130: "stop", 330: "SIGTERM", 930: "drained", 1080: "ended"}
    s.box(130, 60, 200, 110, "still serves", "5 s", size=21)
    s.box(330, 60, 600, 110, "finishes what it has begun", "300 s at most, and takes no more", tone="lit")
    s.box(930, 60, 150, 110, "closes", "10 s", size=21)
    s.axis(300, at, lit=330, start=60, end=1140)
    _span(s, 60, 700, 205, 30)
    s.text(720, 227, "a request of 4 minutes: answered", 20, weight=600)
    s.line((330, 170), (330, 285), color=HAIR)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("key-round", "Apply the rules of\nstores and bus"),
        ("shield-check", "Enforce the\nnetwork policies"),
        ("lock", "Encrypt between\npods"),
        ("copy", "Back up Postgres\nand the tables"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "areas": _areas, "refused": _refused, "rollback": _rollback, "recheck": _recheck, "kept": _kept, "scope": _scope}
    singles |= {"token": _token, "stolen": _stolen, "ends": _ends, "database": _database, "stop": _stop, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"11-{name}.svg")
    for name, frames, frame in (("roll", 4, _roll), ("by-hand", 2, _by_hand), ("grant", 3, _grant), ("doors", 4, _doors), ("network", 2, _network)):
        film(out, f"11-{name}", frames, frame)
