"""The drawings of deck 6: who may do what."""

from pathlib import Path

from svgkit import HAIR, INK, MAGENTA, MUTED, PANEL, TINT, Scene, bars, film


def _overview() -> Scene:
    s = Scene(470)
    alice = s.person(80, 300, "Alice", size=88)
    door = s.box(440, 220, 200, 160, "catalog", icon="door-open", tone="full")
    keys = s.box(420, 10, 240, 90, "identity provider", icon="key-round", size=20)
    rights = s.box(850, 30, 270, 130, "OpenFGA", icon="waypoints", tone="lit")
    table = s.box(850, 280, 270, 130, "segments", icon="table-2")
    s.arrow([alice.right, door.left], "a token", tone="lit")
    s.arrow([keys.bottom, door.top], "public keys")
    s.arrow([(640, 260), rights.left], "may dex~alice write?", tone="lit")
    s.arrow([(640, 345), table.left], "only on a yes")
    return s


CLAIMS = (
    ("kid", "test-loopback-key"),
    ("iss", "http://127.0.0.1:39895"),
    ("aud", "lance-catalog"),
    ("iat", "1798369472"),
    ("exp", "1798370072"),
    ("sub", "CgNib2ISBWxvY2Fs"),
    ("email", "bob@example.com"),
    ("federated_claims", "local, bob"),
    ("signature", "…"),
)
JUDGED = {1: "an issuer we named", 2: "meant for this catalog", 8: "made with that issuer's key"}


def _token(step: int) -> Scene:
    s = Scene(460)
    lit = {1: {1, 2, 3, 4, 8}, 2: {7}, 3: set[int]()}[step]
    s.page(60, 6, 600, 448, "", tone="plain")
    for i, (name, value) in enumerate(CLAIMS):
        y = 26 + i * 47
        if i in lit:
            s.front.append(f'<rect x="76" y="{y}" width="554" height="40" rx="6" fill="{TINT}"/>')
        color = INK if i in lit or step == 3 else MUTED
        s.text(92, y + 27, name, 20, mono=True, color=MAGENTA if i in lit else color)
        s.text(310, y + 27, value, 20, mono=True, color=color)
        if step == 1 and i in JUDGED:
            s.text(700, y + 27, JUDGED[i], 22, weight=600, color=MAGENTA)
    if step == 1:
        s.text(700, 26 + 3.5 * 47 + 27, "begun, and not over", 22, weight=600, color=MAGENTA)
    if step == 2:
        name = s.pill(900, 375, "dex~bob", tone="full", size=30)
        s.arrow([(632, 375), name.left], tone="lit")
        s.text(900, 314, "who it is", 22, weight=600, anchor="middle")
    if step == 3:
        for i, absent in enumerate(("groups", "roles", "scopes")):
            s.pill(900, 130 + i * 90, absent, tone="gone", w=220, size=24)
    return s


def _forged() -> Scene:
    s = Scene(460)
    s.box(430, 10, 300, 100, "identity provider", icon="key-round", size=21)
    mallory = s.person(150, 330, "Mallory", tone="dark", size=88)
    token = s.page(430, 250, 300, 160, "alg: HS256", "signed with the public key", size=24)
    door = s.box(900, 250, 220, 160, "catalog", icon="door-open", tone="full")
    s.arrow([(430, 60), (150, 60), (150, 286)], "the public key", at=(150, 170))
    s.arrow([(730, 60), (1010, 60), (1010, 250)], "the public key, for RS256", tone="lit", at=(1010, 170))
    s.arrow([mallory.right, token.left], tone="dark")
    s.arrow([token.right, door.left], tone="dark")
    s.cross(816, 330, 46)
    return s


FAULTS = (
    ("ended an hour ago", "expired"),
    ("for another service", "wrong_audience"),
    ("changed on the way", "bad_signature"),
    ("a key nobody published", "unknown_key"),
)


def _one_answer() -> Scene:
    s = Scene(450)
    for x, head in ((130, "the token"), (550, "the audit record"), (1000, "what the caller reads")):
        s.text(x, 30, head, 20, weight=600, color=MUTED, anchor="middle")
    answer = s.box(850, 170, 300, 150, "401", "Invalid or expired token", tone="lit", size=40)
    for i, (sent, reason) in enumerate(FAULTS):
        y = 95 + i * 100
        s.text(20, y + 7, sent, 21)
        known = s.pill(550, y, reason, w=250, size=21)
        s.arrow([(275, y), known.left])
        s.arrow([known.right, (answer.x, 215 + i * 20)], tone="lit")
    return s


def _graph(lit: dict[str, str], people: dict[str, str]) -> Scene:
    """The stored grants around one table. `lit` gives a tone to a part or an edge the walk has reached; the rest is faint."""
    s = Scene(480)

    def tone(name: str) -> str:
        return lit.get(name, "faint")

    project = s.box(10, 40, 210, 96, "research", "project", tone=tone("project"), icon="building-2")
    warehouse = s.box(330, 40, 210, 96, "research", "warehouse", tone=tone("warehouse"), icon="warehouse")
    space = s.box(640, 40, 220, 96, "silver", "namespace", tone=tone("namespace"), icon="folder")
    table = s.box(960, 40, 190, 96, "segments", "table", tone=tone("table"), icon="table-2", size=21)
    role = s.box(650, 330, 200, 96, "audio-team", "role", tone=tone("role"), icon="users", size=20)
    alice = s.person(1055, 378, "Alice", tone=people.get("Alice", "faint"))
    bob = s.person(50, 378, "Bob", tone=people.get("Bob", "faint"))
    harry = s.person(180, 378, "Harry", tone=people.get("Harry", "faint"))
    for name, ends, label in (
        ("up-3", [project.right, warehouse.left], "project"),
        ("up-2", [warehouse.right, space.left], "parent"),
        ("up-1", [space.right, table.left], "parent"),
        ("writer", [role.top, space.bottom], "writer"),
        ("assignee", [alice.left, role.right], "assignee"),
        ("member", [bob.top, (50, 136)], "member"),
        ("admin", [harry.top, (180, 136)], "admin"),
    ):
        s.arrow(ends, label, tone=lit.get(name, "plain"))
    return s


def _alice(step: int) -> Scene:
    lit = {"table": "full"}
    if step >= 2:
        lit |= {"up-1": "lit", "namespace": "lit"}
    if step >= 3:
        lit |= {"writer": "lit", "role": "lit"}
    if step == 4:
        lit |= {"assignee": "lit"}
    s = _graph(lit, {"Alice": "lit"})
    s.arrow([(1055, 346), (1055, 136)], "can_write_data" if step == 4 else "can_write_data?", tone="lit", dashed=step < 4)
    if step == 4:
        s.check(1138, 134, 44)
    return s


def _bob(step: int) -> Scene:
    lit = {"table": "other", "up-1": "other", "namespace": "other", "writer": "other", "role": "other"}
    if step == 2:
        lit |= {"up-2": "other", "warehouse": "other", "up-3": "other", "project": "other", "admin": "other"}
    s = _graph(lit, {"Bob": "other"})
    s.cross(846, 334, 40)
    if step == 2:
        s.cross(204, 354, 34)
        s.cross(1138, 134, 44)
        s.text(1055, 180, "403", 30, weight=600, anchor="middle")
        s.text(1055, 212, "can_write_data required", 18, anchor="middle", room=208)
    return s


def _reach() -> Scene:
    s = Scene(460)
    alice = s.person(70, 60, "Alice", tone="lit", size=80)
    top = s.box(480, 15, 220, 90, "research", "warehouse", icon="warehouse")
    s.arrow([alice.right, top.left], "reader", tone="full")
    left, right = s.box(210, 180, 220, 80, "bronze", icon="folder"), s.box(825, 180, 220, 80, "silver", icon="folder")
    for space in (left, right):
        s.arrow([top.bottom, (590, 142), (space.top[0], 142), space.top], head=False)
    for x, name, under in ((20, "recordings", left), (230, "stations", left), (440, "tomorrow", left), (740, "segments", right), (950, "speakers", right)):
        gone = name == "tomorrow"
        table = s.box(x, 340, 180, 100, name, icon="table-2", tone="lit", size=19)
        down, across = under.bottom, table.top[0]
        s.arrow([down, table.top] if down[0] == across else [down, (down[0], 300), (across, 300), table.top], head=False)
        s.check(x + 180, 342, 32)
        if gone:
            s.front.append(f'<rect x="{x}" y="340" width="180" height="100" rx="12" fill="none" stroke="#ffffff" stroke-width="3" stroke-dasharray="7 9"/>')
    return s


RUNGS = (("describer", "sees the columns"), ("reader", "reads rows"), ("writer", "writes rows"), ("modifier", "drops, renames"), ("owner", "grants"))


def _ladder() -> Scene:
    s = Scene(460)
    for i, (rung, act) in enumerate(RUNGS):
        x = 20 + i * 228
        for level in range(i):
            s.path(f"M{x},{340 - level * 80} h208 v72 h-208 Z", "faint", fill=PANEL)
        s.box(x, 340 - i * 80, 208, 72, act, tone="lit", size=20)
        s.text(x + 104, 446, rung, 23, weight=600, anchor="middle")
    return s


def _rename() -> Scene:
    s = Scene(430)
    first = s.pill(150, 100, "interviews", tone="plain", w=230, size=22)
    s.text(150, 52, "renamed from recordings", 18, color=MUTED, anchor="middle")
    second = s.pill(150, 330, "recordings", tone="plain", w=230, size=22)
    s.text(150, 385, "a new table, the old name", 18, color=MUTED, anchor="middle")
    old = s.box(470, 40, 260, 120, "16d08e1f…", icon="table-2", tone="lit")
    new = s.box(470, 270, 260, 120, "another uuid", icon="table-2")
    bob = s.person(1040, 100, "Bob", tone="lit", size=88)
    s.arrow([first.right, old.left])
    s.arrow([second.right, new.left])
    s.arrow([bob.left, old.right], "reader", tone="lit")
    s.arrow([(1040, 180), (1040, 330), new.right], "", dashed=True, tone="dark")
    s.cross(885, 330, 44)
    return s


def _hidden(step: int) -> Scene:
    s = Scene(440)
    s.zone(240, 10, 900, 230, "research$bronze")
    who = s.person(90, 130, "a stranger" if step == 1 else "Bob", tone="plain" if step == 1 else "lit", size=88)
    for i, name in enumerate(("recordings", "stations", "nothing")):
        x = 270 + i * 290
        seen = step == 2 and i == 0
        s.box(x, 70, 250, 130, name, "" if i < 2 else "no such table", icon="table-2" if i < 2 else "", tone="gone" if i == 2 else ("lit" if seen else "plain"))
        s.text(x + 125, 318, "403" if step == 1 else ("200" if seen else "404"), 46, weight=600, anchor="middle", color=MAGENTA if (step == 2 and i) else INK)
    if step == 2:
        s.arrow([who.right, (270, 130)], "reader", tone="lit")
        s.brace(570, 1090, 350, "not found, in the same words", color=MAGENTA)
    return s


def _pass_on() -> Scene:
    s = Scene(430)
    s.person(90, 180, "Bob", tone="plain", size=92)
    s.pill(100, 300, "reader", size=20)
    s.pill(100, 356, "pass_grants", size=20)
    may = s.pill(480, 90, "reader", tone="lit", w=200, size=26)
    not_ = s.pill(480, 300, "writer", tone="dark", w=200, size=26)
    erin = s.person(850, 90, "Erin", tone="lit", size=92)
    s.arrow([(142, 165), may.left], tone="lit")
    s.arrow([(142, 200), not_.left], tone="dark")
    s.arrow([may.right, erin.left], tone="lit")
    s.check(890, 54, 38)
    s.cross(650, 300, 46)
    s.text(692, 308, "403 can_grant_writer required", 23, weight=600)
    return s


def _own_access() -> Scene:
    s = Scene(430)
    frank = s.person(430, 230, "Frank", size=100)
    s.pill(430, 356, "manage_grants", size=21)
    erin = s.person(950, 230, "Erin", tone="lit", size=100)
    s.arrow([frank.right, erin.left], "reader", tone="lit")
    s.check(992, 190, 40)
    s.arrow([frank.top, (430, 70), (160, 70), (160, 230), frank.left], "reader", tone="dark")
    s.cross(160, 150, 46)
    s.text(200, 158, "403", 26, weight=600)
    return s


def _timed() -> Scene:
    s = Scene(420)
    zero, hour = 100, 170
    s.box(zero, 30, 6 * hour, 62, "the tuple stays in the store", tone="plain", size=21)
    s.box(zero, 112, 4 * hour, 62, "it counts for 4 h", tone="lit", size=21)
    s.axis(310, {zero: "granted", zero + 3 * hour: "3 h", zero + 4 * hour: "4 h", zero + 5 * hour: "5 h"}, lit=zero + 4 * hour, start=zero)
    s.text(zero, 252, "may they read?", 21, weight=600)
    s.check(zero + 3 * hour, 246, 46)
    s.cross(zero + 5 * hour, 246, 46)
    return s


def _for_good() -> Scene:
    s = Scene(420)
    s.text(190, 76, "Erin writes", 21, weight=600, anchor="end")
    s.box(210, 40, 240, 56, "4 h", tone="plain", size=20)
    s.text(190, 166, "Bob would write", 21, weight=600, anchor="end", color=MUTED)
    s.box(210, 130, 860, 56, "for good", tone="gone", size=20)
    s.axis(290, {210: "now", 450: "4 h", 1070: "9999-12-31"}, lit=1070, start=210)
    s.front.append(f'<path d="M740,276 l-8,28 M756,276 l-8,28" stroke="{MUTED}" stroke-width="3" stroke-linecap="round"/>')
    s.arrow([(1070, 74), (1070, 40)], head=False, tone="dark")
    s.text(1070, 30, "asked here", 21, weight=600, anchor="middle", color=MAGENTA)
    s.cross(1070, 74, 44)
    return s


def _admins(step: int) -> Scene:
    s = Scene(460)
    project = s.box(465, 20, 230, 110, "research", "project", icon="building-2")
    alice = s.person(150, 75, "Alice", tone="lit", size=80)
    harry = s.person(1010, 75, "Harry", tone="other" if step == 1 else "gone", size=80)
    s.arrow([alice.right, project.left], "admin", tone="lit")
    s.arrow([harry.left, project.right], "admin", tone="other" if step == 1 else "gone")
    s.pill(580, 180, "revision:2" if step == 1 else "revision:3", tone="plain" if step == 1 else "lit", size=22)
    for x, other, tone in ((20, "harry", "lit"), (800, "alice", "other")):
        page = s.page(x, 240, 340, 190, "", tone=tone)
        for i, line in enumerate((f"delete {other}, admin", "delete revision:2", "write  revision:3")):
            s.text(x + 28, 300 + i * 42, line, 20, mono=True, color=INK if i == 1 or step == 2 else MUTED)
        if step == 1:
            s.arrow([(page.x + 340, 336), (560, 336), (560, 205)] if x == 20 else [(page.x, 336), (600, 336), (600, 205)], tone=tone)
        elif x == 20:
            s.check(page.x + 340, 424, 48)
        else:
            s.cross(page.x, 424, 48)
            s.path(f"M{x + 28},335 H{x + 235}", "dark", fill="none", width=2)
            s.text(page.x - 40, 432, "409", 28, weight=600, anchor="end")
    return s


def _revoked(step: int) -> Scene:
    s = Scene(430)
    zero, minute = 230, 50
    revoke, end = zero + 5 * minute, zero + 15 * minute
    s.text(zero - 20, 84, "asks the catalog", 21, weight=600, anchor="end", color=INK if step == 1 else MUTED)
    s.box(zero, 50, 5 * minute, 56, "200", tone="plain" if step == 1 else "faint", size=22)
    s.box(revoke, 50, 13 * minute, 56, "403", tone="dark" if step == 1 else "faint", size=22)
    if step == 1:
        s.cross(755, 78, 34)
    if step == 2:
        s.text(zero - 20, 174, "uses a credential", 21, weight=600, anchor="end")
        s.box(zero, 140, 5 * minute, 56, "opens files", size=20)
        s.box(revoke, 140, 10 * minute, 56, "still opens files", tone="full", size=22)
    s.axis(290, {zero: "credential\nhanded out", revoke: "revoked", end: "15 min"}, lit=revoke, start=zero)
    return s


RECORD = (
    ("who", "audit.subject", "dex~bob"),
    ("what", "audit.relation", "can_write_data"),
    ("where", "audit.table", "research$bronze$recordings"),
    ("answer", "audit.outcome", "deny"),
)


def _record() -> Scene:
    s = Scene(400)
    s.page(210, 10, 780, 380, "", tone="plain")
    for i, (question, field, value) in enumerate(RECORD):
        y = 88 + i * 84
        s.text(180, y, question, 26, weight=600, color=MAGENTA, anchor="end")
        s.text(250, y, field, 21, mono=True, color=MUTED)
        s.text(500, y, value, 23, mono=True)
        if i:
            s.back.append(f'<path d="M250,{y - 50} H940" stroke="{HAIR}"/>')
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("table-2", "A reader reads\nevery column"),
        ("git-branch", "A branch has no\nrights of its own"),
        ("key-round", "A token cannot be\ncalled back"),
        ("users", "What Bob granted\noutlives Bob's right"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "forged": _forged, "one-answer": _one_answer, "reach": _reach, "ladder": _ladder, "rename": _rename}
    singles |= {"pass-on": _pass_on, "own-access": _own_access, "timed": _timed, "for-good": _for_good, "record": _record, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"06-{name}.svg")
    for name, frames, frame in (
        ("token", 3, _token),
        ("alice", 4, _alice),
        ("bob", 2, _bob),
        ("hidden", 2, _hidden),
        ("admins", 2, _admins),
        ("revoked", 2, _revoked),
    ):
        film(out, f"06-{name}", frames, frame)
    reads = [
        ("yes, from the table", 8, "8"),
        ("yes, from its namespace", 17, "17"),
        ("yes, from the warehouse", 24, "24"),
        ("yes, from the project", 35, "35"),
        ("no", 36, "36"),
    ]
    bars(reads, lit=(4,), row_h=80).save(out / "06-reads.svg")
