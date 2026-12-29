"""The drawings of deck 5: a write, end to end."""

import itertools
from pathlib import Path

from svgkit import INK, MAGENTA, MUTED, Scene, bars, film


def _overview() -> Scene:
    s = Scene(430)
    alice = s.person(70, 170, "Alice's job", icon="workflow", size=84)
    door = s.box(290, 95, 170, 150, "catalog", icon="door-open", tone="full")
    s.bucket(570, 90, 330, 190)
    for n in (1, 2, 3):
        s.page(592 + (n - 1) * 98, 120, 88, 110, str(n), tone="lit" if n == 3 else "plain", size=30)
    event = s.envelope(1010, 140.3, 90, tone="plain")
    s.arrow([alice.right, door.left], "rows", tone="lit")
    s.arrow([door.right, (570, 170)], tone="lit")
    s.arrow([(900, 170), event.left])
    for x1, x2, words in ((270, 480, "judged"), (788, 876, "committed"), (985, 1125, "announced")):
        s.brace(x1, x2, 320, words, color=INK)
    return s


GATES = (
    ("key-round", "may you\nwrite here?"),
    ("warehouse", "does it\ntake writes?"),
    ("workflow", "which run\nis this?"),
    ("eye", "may you read\nits inputs?"),
)


def _gates(step: int) -> Scene:
    s = Scene(400)
    who = s.person(56, 150, "Alice" if step == 1 else "Bob", tone="lit" if step == 1 else "other", size=80)
    tone = "lit" if step == 1 else "faint"
    gates = [
        s.box(165 + i * 205, 60, 165, 180, words, icon=name, tone="dark" if step == 2 and i == 0 else tone, size=20) for i, (name, words) in enumerate(GATES)
    ]
    s.bucket(1020, 90, 130, 125)
    s.page(1052, 105, 66, 82, "3" if step == 1 else "", tone="lit" if step == 1 else "gone", size=28)
    stops = [who, *gates] if step == 1 else [who, gates[0]]
    for a, b in itertools.pairwise(stops):
        s.arrow([a.right, b.left], tone="lit" if step == 1 else "other")
    if step == 1:
        s.arrow([gates[-1].right, (1022, 150)], tone="lit")
        for gate in gates:
            s.check(gate.bottom[0], 240, 36)
    else:
        s.cross(gates[0].bottom[0], 240, 40)
        s.text(165, 305, "403 can_write_data required", 20, weight=600)
        s.text(780, 305, "never asked, never told", 20, color=MUTED, anchor="middle")
    return s


def _rule() -> Scene:
    s = Scene(440)
    s.zone(20, 20, 330, 400, "research$bronze")
    s.box(55, 90, 260, 130, "recordings", icon="table-2")
    s.box(55, 250, 260, 130, "notes", icon="table-2")
    s.zone(400, 20, 740, 400, "research$silver", tone="lit")
    s.pill(1000, 58, "requires_run", tone="full", size=18)
    s.box(435, 90, 260, 130, "segments", icon="table-2", tone="lit")
    s.box(435, 250, 260, 130, "speakers", icon="table-2", tone="lit")
    s.zone(740, 110, 360, 270, "research$silver$clean", tone="lit")
    s.box(790, 190, 260, 130, "phrases", icon="table-2", tone="lit")
    return s


def _stamp() -> Scene:
    s = Scene(440)
    s.page(90, 30, 290, 370, "version 2", tone="plain", size=32)
    facts = (
        ("run_id", "31b0935a…", "plain"),
        ("job", "split-recordings", "plain"),
        ("inputs", "recordings, version 2", "plain"),
        ("author", "dex~alice", "lit"),
    )
    for i, (what, value, tone) in enumerate(facts):
        y = 40 + i * 92
        tag = s.box(670, y, 270, 72, value, tone=tone, size=20)
        s.text(645, y + 43, f"sjobod.{what}", 20, anchor="end", mono=True)
        s.arrow([(380, y + 36), (440, y + 36)], head=False, tone=tone)
        if tone == "lit":
            s.text(tag.x + tag.w + 18, y + 32, "from the token,\nnot the client", 19, color=MAGENTA, weight=600)
    return s


def _race(step: int) -> Scene:
    s = Scene(480)
    s.bucket(150, 270, 860, 180)
    for n in range(1, 5):
        s.page(190 + (n - 1) * 132, 295, 100, 122, str(n), tone="faint", size=34)
    five, six = (190 + 4 * 132, 295), (190 + 5 * 132, 295)
    a = s.person(five[0] - 150, 70, "Alice", tone="lit", size=70)
    b = s.person(six[0] + 160, 70, "Bob", tone="other", size=70)
    if step == 1:
        s.page(*five, 100, 122, "5", tone="gone", size=34)
        left, right = s.page(five[0] - 70, 40, 72, 88, "5", tone="lit", size=26), s.page(six[0] + 10, 40, 72, 88, "5", tone="other", size=26)
        s.arrow([left.bottom, (five[0] + 34, 295)], tone="lit")
        s.arrow([right.bottom, (five[0] + 76, 295)], tone="other")
        return s
    s.page(*five, 100, 122, "5", tone="lit", size=34)
    s.text(a.x + 100, 78, "200", 24, weight=600, color=MAGENTA)
    if step == 2:
        lost = s.page(six[0] + 10, 40, 72, 88, "5", tone="other", size=26)
        s.cross(lost.x, lost.y + lost.h, 38)
        s.text(six[0] - 30, 92, "412", 24, weight=600, anchor="end")
        s.arrow([(six[0] + 46, 128), (six[0] + 46, 200), (five[0] + 50, 200), (five[0] + 50, 295)], tone="other")
        s.text(five[0] + 30, 240, "If-None-Match: *", 21, anchor="end", mono=True)
    if step == 3:
        s.page(six[0] + 10, 40, 72, 88, "6", tone="other", size=26)
        s.arrow([(five[0] + 100, 330), (six[0] + 36, 330), (six[0] + 36, 128)], "read 5,\nplan again", tone="other", at=(six[0] + 36, 210))
    if step == 4:
        s.page(*six, 100, 122, "6", tone="other", size=34)
        s.text(b.x - 26, 78, "200", 24, weight=600, color=INK, anchor="end")
    return s


def _stamped(step: int) -> Scene:
    s = Scene(470)
    s.bucket(60, 220, 1040, 220)
    for n in (1, 2, 3):
        s.page(110 + (n - 1) * 132, 255, 100, 122, str(n), tone="faint", size=34)
    s.page(110 + 3 * 132, 255, 100, 122, "4", tone="lit" if step == 3 else "gone", size=34)
    draft = s.page(860, 255, 150, 122, "no number", tone="lit" if step < 3 else "faint", size=20)
    if step == 1:
        lance = s.box(845, 30, 180, 100, "Lance", "writes it all", tone="plain")
        s.arrow([lance.bottom, draft.top], tone="lit")
    if step == 2:
        for i, words in enumerate(("the contract", "the primary key", "the labels")):
            s.text(700, 52 + i * 46, words, 22, anchor="end")
            s.check(728, 45 + i * 46, 32)
        eye = s.box(845, 30, 180, 100, "catalog", icon="eye", tone="full")
        s.arrow([eye.bottom, draft.top], tone="lit")
    if step == 3:
        s.arrow([(870, 255), (870, 130), (556, 130), (556, 255)], "copy, only if there is no 4", tone="lit")
    return s


def _turn() -> Scene:
    s = Scene(390)
    s.text(20, 50, "Racing", 24, weight=600)
    s.text(20, 82, "a schema change against\na tight loop of appends", 18, color=MUTED)
    for i in range(10):
        s.cross(330 + i * 72, 70, 44)
    s.text(1150, 78, "all 10 lost", 22, weight=600, anchor="end")
    s.line((20, 205), (1140, 205), color="#ddd3d6")
    s.text(20, 285, "With a turn", 24, weight=600, color=MAGENTA)
    s.text(20, 317, "after the first loss,\nthe others wait", 18, color=MUTED)
    s.cross(330, 305, 44)
    held = s.box(380, 270, 540, 70, "its turn: 30 seconds at most", tone="lit")
    s.check(978, 305, 46)
    s.arrow([held.right, (955, 305)], tone="lit", head=False)
    s.text(1150, 313, "lands", 22, weight=600, anchor="end", color=MAGENTA)
    return s


def _key(step: int) -> Scene:
    s = Scene(430)
    client = s.person(80, 170, "your job", icon="workflow", tone="lit", size=90)
    door = s.box(480, 90, 180, 160, "catalog", icon="door-open", tone="full")
    s.bucket(850, 70, 260, 220)
    page = s.page(910, 95, 136, 150, "version 4", "k7", tone="lit", size=20)
    s.arrow([(client.right[0], 140), (480, 140)], "append, key k7" if step == 1 else "the same, key k7", tone="lit")
    s.arrow([(door.right[0], 170), (page.x, 170)] if step == 1 else [(page.x, 170), (door.right[0], 170)], "" if step == 1 else "k7 is here", tone="lit")
    if step == 1:
        s.arrow([(480, 205), (330, 205)], dashed=True, tone="dark", head=False)
        s.cross(318, 205, 40)
        s.text(318, 262, "the answer is lost", 20, anchor="middle", weight=600)
    else:
        s.arrow([(480, 205), (client.right[0], 205)], "200, version 4", tone="lit")
    return s


def _difference() -> Scene:
    s = Scene(440)
    s.text(20, 98, "version 4", 22, weight=600, color=MUTED)
    s.text(20, 288, "version 5,", 22, weight=600)
    s.text(20, 318, "as Bob's client\nwrote it", 18, color=MUTED)
    for i, name in enumerate(("a", "b", "c")):
        s.page(240 + i * 215, 30, 130, 116, name, tone="plain", size=30)
        s.arrow([(305 + i * 215, 146), (305 + i * 215, 220)], head=False)
    s.page(240, 220, 130, 116, "a", size=30)
    s.check(370, 336, 36)
    s.page(455, 220, 130, 116, "b", tone="dark", size=30)
    s.cross(585, 336, 40)
    s.text(520, 384, "changed,\nand not said", 20, weight=600, anchor="middle")
    s.page(670, 220, 130, 116, "c", size=30)
    s.check(800, 336, 36)
    s.page(885, 220, 130, 116, "d", tone="lit", size=30)
    s.check(1015, 336, 36)
    s.text(950, 384, "new: its footer\nis read", 20, anchor="middle")
    return s


def _contract() -> Scene:
    s = Scene(400)
    s.page(30, 30, 330, 208, "", tone="plain")
    s.text(60, 88, "the contract", 23, weight=600)
    s.code(60, 122, ["start_s  double", "text     string"], lit=[0], size=20)
    s.table(
        500,
        30,
        [210, 180, 250],
        [["recording", "start_s", "text"], ["r-001", "0.0", "god morgon"], ["r-001", "4.2", "och välkomna"], ["r-002", "0.0", "tack"]],
        tones={(0, 1): "gone", (1, 1): "gone", (2, 1): "gone", (3, 1): "gone"},
        row_h=52,
    )
    s.arrow([(360, 140), (500, 140)], tone="lit", head=False)
    s.cross(526, 316, 48)
    s.text(566, 325, "409 column 'start_s' is gone", 23, weight=600)
    return s


MOMENTS = {90: "judged", 330: "files\nwritten", 580: "committed", 830: "recorded", 1070: "published"}


def _death(step: int) -> Scene:
    s = Scene(420)
    if step == 1:
        s.zone(20, 20, 470, 350, "killed here: litter")
        s.zone(670, 20, 470, 350, "killed here: a version nobody knows of", tone="lit")
    s.axis(210, MOMENTS, lit=580)
    if step == 2:
        for x1, x2, who, when in (
            (330, 570, "maintenance", "after 7 days"),
            (590, 820, "reconciler", "in 10 to 20 minutes"),
            (840, 1070, "relay", "in 5 to 15 seconds"),
        ):
            s.box((x1 + x2) / 2 - 108, 50, 216, 84, who, when, tone="lit" if x1 > 500 else "plain")
            s.arrow([((x1 + x2) / 2, 134), ((x1 + x2) / 2, 203)], tone="lit" if x1 > 500 else "plain")
    if step == 3:
        s.front.append(f'<path d="M598,210 H820" stroke="{INK}" stroke-width="9" stroke-dasharray="3 14" stroke-linecap="round"/>')
        s.cross(708, 210, 44)
        s.text(708, 60, "the version stands,\nand its author was not yet written down", 20, weight=600, anchor="middle")
        s.arrow([(708, 105), (708, 186)], tone="dark")
        s.text(580, 345, "counted, and an alert fires: CatalogCommitsUnauthored", 20, color=MUTED, anchor="middle")
    return s


def _outbox(step: int) -> Scene:
    s = Scene(440)
    s.text(20, 98, "versions", 22, weight=600, color=MUTED)
    s.text(20, 338, "events", 22, weight=600, color=MUTED)
    for i, n in enumerate((3, 4, 5, 6)):
        x = 220 + i * 230
        missing = n == 5
        page = s.page(x, 20, 120, 140, str(n), tone="lit" if missing else "faint", size=36)
        event = s.envelope(x + 10, 296, 100, tone=("gone" if step == 1 else "lit") if missing else "faint")
        if not missing:
            s.arrow([page.bottom, event.top], tone="faint")
        elif step == 2:
            box = s.box(x - 30, 190, 180, 62, "reconciler", tone="full", size=20)
            s.arrow([page.bottom, box.top], tone="lit")
            s.arrow([box.bottom, event.top], tone="lit")
    return s


def _name() -> Scene:
    s = Scene(430)
    s.person(70, 150, "Mallory", tone="dark", size=84)
    forged = s.page(190, 70, 200, 200, "version 7", "author:\ndex~alice", tone="plain")
    record = s.table(540, 70, [130, 190], [["version", "author"], ["5", "dex~alice"], ["6", "dex~bob"], ["7", "no row"]], tones={3: "lit"}, row_h=50)
    s.text(700, 310, "written by the catalog alone", 20, color=MUTED, anchor="middle")
    event = s.envelope(990, 130, 120, tone="gone")
    s.arrow([forged.right, (540, 170)], "is it so?", tone="lit")
    s.arrow([(record.x + record.w, 170), (event.x, 170)], tone="dark")
    s.cross(1110, 207, 44)
    s.text(1050, 262, "announced\nfor nobody", 20, weight=600, anchor="middle")
    return s


def _same_id() -> Scene:
    s = Scene(470)
    page = s.page(30, 112, 170, 190, "version 6", tone="plain")
    event = s.envelope(890, 160.8, 140, tone="lit")
    for i, who in enumerate(("the request", "another replica", "the reconciler")):
        box = s.box(370, 30 + i * 132, 230, 90, who)
        s.arrow([(page.x + page.w, 175 + i * 40), box.left] if i != 1 else [page.right, box.left])
        s.arrow([box.right, (event.x, 207 + (i - 1) * 26)], tone="lit")
    s.text(960, 300, "b7c6ef01-352f…", 22, weight=600, anchor="middle", color=MAGENTA)
    s.text(960, 332, "one row, one event", 20, anchor="middle", color=MUTED)
    s.code(230, 420, ["HMAC(table, branch, version, transaction)"], size=21)
    return s


def _grant() -> Scene:
    s = Scene(400)
    first = s.pill(130, 120, "intended", tone="lit", w=190, size=22)
    s.text(130, 190, "before the grant", 20, anchor="middle", color=MUTED)
    asks = s.box(360, 60, 300, 120, "does the grant stand?", "in doubt, ask OpenFGA", tone="plain", size=20)
    owed = s.pill(830, 120, "owed", tone="lit", w=140, size=22)
    sent = s.pill(1070, 120, "sent", tone="full", w=130, size=22)
    drop = s.pill(510, 320, "deleted", tone="gone", w=160, size=22)
    s.arrow([first.right, asks.left], tone="lit")
    s.arrow([asks.right, owed.left], "yes", tone="lit")
    s.arrow([owed.right, sent.left], tone="lit")
    s.arrow([asks.bottom, drop.top], "no")
    return s


def _answers() -> Scene:
    s = Scene(420)
    for i, (answer, tone, below) in enumerate(
        (("200", "lit", "it stands"), ("4xx", "none", "nothing was committed"), ("5xx, or silence", "gone", "look, or send the same key"))
    ):
        x = 30 + i * 385
        s.text(x + 165, 44, answer, 30, weight=600, anchor="middle", color=INK)
        s.bucket(x + 45, 90, 240, 200)
        if tone != "none":
            s.page(x + 110, 115, 110, 134, "4" if tone == "lit" else "?", tone=tone, size=38)
        s.text(x + 165, 344, below, 22, anchor="middle", weight=600, color=MAGENTA if tone == "lit" else INK)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("git-commit-horizontal", "One version at a\ntime per branch"),
        ("circle-help", "A named run\nmay be a lie"),
        ("eye", "A contract\nsees no values"),
        ("copy", "An event can\ncome twice"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "rule": _rule, "stamp": _stamp, "turn": _turn, "difference": _difference, "contract": _contract, "name": _name}
    singles |= {"same-id": _same_id, "grant": _grant, "answers": _answers, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"05-{name}.svg")
    for name, frames, frame in (
        ("gates", 2, _gates),
        ("race", 4, _race),
        ("stamped", 3, _stamped),
        ("key", 2, _key),
        ("death", 3, _death),
        ("outbox", 2, _outbox),
    ):
        film(out, f"05-{name}", frames, frame)
    counted = [("Bob, who has no grant", 0, "0"), ("Alice, naming no run", 0, "0"), ("Alice, with a run", 3, "3"), ("the same, with a key", 11, "11")]
    bars(counted, lit=(0, 1)).save(out / "05-writes.svg")
