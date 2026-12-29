"""The drawings of deck 10: the catalog's records."""

from pathlib import Path

from svgkit import INK, MAGENTA, MUTED, WHITE, Scene, film


def _overview() -> Scene:
    s = Scene(430)
    s.text(250, 40, "the object store", 22, weight=600, anchor="middle", color=MUTED)
    s.bucket(30, 80, 440, 290)
    for i, n in enumerate((1, 2, 3)):
        s.page(72 + i * 122, 105, 104, 126, str(n), size=34)
    s.page(72, 252, 348, 80, "__manifest", "which name is which table", size=20, mono=True)
    s.text(845, 40, "Postgres", 22, weight=600, anchor="middle", color=MUTED)
    rows = [
        ["name", "protected", "dropped_at", "owed_step"],
        ["…recordings", "true", "", ""],
        ["…segments", "false", "29 Dec", "drop"],
        ["…speakers", "false", "", ""],
    ]
    s.table(540, 105, [180, 135, 150, 145], rows, tones={2: "lit"}, row_h=57)
    return s


def _children() -> Scene:
    s = Scene(450)
    row = s.table(60, 20, [280, 240, 200], [["name", "claimed_path", "dropped_at"], ["…segments", "research/fec0…", "29 Dec"]], tones={1: "gone"}, row_h=48)
    for i, name in enumerate(("contracts", "labels", "commit_authors", "10 more")):
        box = s.box(40 + i * 195, 260, 175, 90, name, tone="gone", size=20)
        s.arrow([(box.top[0], row.y + row.h), box.top], tone="gone", head=False)
    s.zone(850, 20, 290, 400, "stands on its own", tone="lit")
    s.box(875, 90, 240, 120, "provenance", icon="waypoints", tone="lit", size=20)
    s.box(875, 260, 240, 120, "erasure_obligations", icon="file-check", tone="lit", size=20)
    return s


HEAD = ["name", "protected", "dropped_at"]


def _race(step: int, *, asked: bool) -> Scene:
    """Alice protects a table while Bob drops it. `asked` says whether his question is part of his change."""
    s = Scene(450)
    alice = s.person(80, 124, "Alice", tone="lit", size=92)
    bob = s.person(1080, 124, "Bob", tone="other", size=92)
    changed = step == 2
    dropped = changed and not asked
    row = s.table(
        320,
        60,
        [200, 150, 170],
        [HEAD, ["…segments", "true" if changed else "false", "now" if dropped else ""]],
        tones={(1, 1): "lit" if changed or asked else "other", (1, 2): "other" if dropped else "plain"},
        row_h=64,
    )
    if changed or asked:
        s.arrow([alice.right, row.left], "protect it", tone="faint" if changed and asked else "lit")
    if asked:
        s.arrow([bob.left, row.right], "0 rows" if changed else "waits", tone="other", dashed=not changed)
        s.code(320, 260, ["UPDATE sjobod.governed_objects", "   SET dropped_at = now(), …", " WHERE … AND protected IS false"], lit=[2], size=24)
        if changed:
            s.cross(295, 351, 42)
            s.text(1080, 258, "409", 32, weight=600, anchor="middle")
        return s
    s.pill(1080, 250, "it is not", tone="other")
    s.code(320, 232, ["SELECT protected FROM …", "UPDATE … SET dropped_at = now(), …"], lit=[step - 1], size=24)
    if changed:
        s.arrow([bob.left, row.right], "drop it", tone="other")
        s.cross(344, 380, 48)
        s.text(384, 390, "protected, and dropped", 28, weight=600)
    else:
        s.arrow([row.right, bob.left], "protected?", tone="other")
    return s


def _inside() -> Scene:
    s = Scene(450)
    s.zone(60, 30, 780, 390, "research/imports/audio", tone="lit")
    for i in range(2):
        s.page(100 + i * 145, 165, 120, 146, "Alice's", tone="lit", size=22)
    s.zone(420, 90, 380, 290, "part-1", tone="other")
    for i in range(2):
        s.page(470 + i * 150, 165, 120, 146, "Bob's", tone="other", size=22)
    s.icon(1010, 170, "trash-2", 110, INK)
    s.text(1010, 275, "Alice's table is\ndropped, and purged", 22, weight=600, anchor="middle")
    s.arrow([(940, 170), (840, 170)], tone="dark")
    s.cross(800, 380, 46)
    return s


def _locks() -> Scene:
    s = Scene(450)
    rows = [
        ["", "research", "imports", "audio", "part-1", "text"],
        ["Alice", "shared", "shared", "alone", "", ""],
        ["Bob", "shared", "shared", "waits", "alone", ""],
        ["Erin", "shared", "shared", "", "", "alone"],
    ]
    s.table(150, 60, [140, 160, 160, 160, 160, 160], rows, tones={(1, 3): "lit", (2, 3): "other"}, row_h=72)
    s.brace(300, 600, 362, "several at once")
    s.brace(620, 760, 362, "one at a time", color=MAGENTA)
    return s


def _found() -> Scene:
    s = Scene(420)
    rows = [["claimed_path", "name"], ["research/imports/audio", "…recordings"], ["research/imports/text", "…notes"]]
    table = s.table(60, 60, [330, 220], rows, tones={1: "lit"}, row_h=58)
    bob = s.person(1030, 118, "Bob", tone="other", size=84)
    s.arrow([bob.left, (table.x + table.w, 118)], "audio/part-1 ?", tone="other")
    s.cross(table.x + table.w + 26, 118, 42)
    s.text(60, 330, "400", 32, weight=600)
    s.code(145, 303, ["register location 'imports/audio/part-1' equals, contains", "or sits under another table's location"], size=22)
    return s


def _drop(step: int) -> Scene:
    s = Scene(480)
    marked = step >= 2
    owed = step in {2, 3}
    s.text(215, 32, "the row", 22, weight=600, anchor="middle", color=MUTED)
    s.table(
        30,
        52,
        [150, 220],
        [["name", "…segments"], ["dropped_at", "29 Dec 05:39" if marked else ""], ["owed_step", "drop" if owed else ""]],
        tones={(1, 1): "lit" if step == 2 else "plain", (2, 1): "lit" if owed or step == 4 else "plain"},
        row_h=78,
    )
    s.text(980, 32, "the name", 22, weight=600, anchor="middle", color=MUTED)
    s.bucket(820, 60, 320, 250)
    s.page(890, 78, 180, 200, "", tone="lit" if step == 4 else "plain")
    s.text(908, 124, "__manifest", 18, mono=True, color=MUTED)
    s.text(980, 175, "…recordings", 20, anchor="middle")
    if step < 4:
        s.text(980, 218, "…segments", 20, anchor="middle", weight=600)
    x, y = 500, 115
    if step in {1, 2}:
        request = s.box(x, y, 200, 108, "drop", "the request", tone="full" if step == 1 else "dark")
        s.arrow([request.left, (400, 169)], tone="lit" if step == 1 else "faint")
        if step == 1:
            s.arrow([request.right, (826, 169)], tone="lit")
        else:
            s.cross(x + 200, y, 46)
    if step == 3:
        timer = s.box(x, y, 200, 108, "owed-steps", "the timer", tone="full")
        s.arrow([(400, 169), timer.left], tone="lit")
        s.arrow([timer.right, (826, 169)], tone="lit")
    said = {2: ("409", "the drop of table … is unfinished"), 3: ("409", "the drop of table … is unfinished"), 4: ("404", "table … not found")}
    if step in said:
        code, words = said[step]
        s.person(420, 410, "", size=60, tone="plain")
        s.text(475, 419, code, 28, weight=600)
        s.text(545, 418, words, 21, color=MUTED)
    return s


def _rename(step: int) -> Scene:
    s = Scene(450)
    s.bucket(60, 30, 1040, 215)
    for i, names in enumerate(("…segments", "", "…phrases")):
        x = 160 + i * 330
        tone = "faint" if i == 0 else ("gone" if step == 1 else "lit") if i == 2 else ("lit" if step == 1 else "faint")
        page = s.page(x, 45, 180, 165, "", tone=tone)
        s.text(x + 16, 100, "__manifest", 18, mono=True, color=MUTED)
        if names:
            s.text(page.centre[0], 155, names, 21, weight=600, anchor="middle", color=INK if step == 2 and i == 2 else MUTED)
        if i:
            s.arrow([(x - 150, 128), (x, 128)], tone="gone" if step == 1 and i == 2 else "lit" if step == 2 and i == 2 else "faint")
    if step == 1:
        s.cross(745, 128, 44)
    rows = (
        [["name", "owed_step", "owed_detail"], ["…segments", "rename", "destination: …phrases"]]
        if step == 1
        else [["name", "owed_step", "owed_detail"], ["…phrases", "", ""]]
    )
    s.table(190, 300, [230, 190, 360], rows, tones={(1, 2): "lit"} if step == 1 else {(1, 0): "lit"}, row_h=60)
    return s


def _lease() -> Scene:
    s = Scene(430)
    start, minute = 300, 48.0
    for y, words, sub in ((90, "It failed", "and said so"), (290, "It was killed", "or it is only slow")):
        s.text(20, y + 2, words, 24, weight=600)
        s.text(20, y + 32, sub, 19, color=MUTED)
        s.line((start if y == 90 else 1044, y), (1130, y), width=3)
        s.cross(start, y, 40)
    s.check(start + minute, 90, 40)
    s.text(start + minute + 34, 60, "next tick, at most 30 seconds later", 21, weight=600, color=MAGENTA)
    lease = s.box(start + 24, 262, 15 * minute - 24, 56, "its lease: 15 minutes", tone="lit", size=21)
    s.check(lease.x + lease.w + 24, 290, 40)
    return s


def _lock() -> Scene:
    s = Scene(440)
    for i in range(3):
        won = i == 1
        x = 120 + i * 340
        pod = s.box(x, 20, 240, 80, f"pod-{i + 1}", tone="full" if won else "plain", icon="server")
        s.arrow([pod.bottom, (pod.bottom[0], 190)] if won else [pod.bottom, (pod.bottom[0], 150)], tone="lit" if won else "plain", head=won)
        if not won:
            s.cross(pod.bottom[0], 158, 40)
    s.icon(580, 212, "lock", 46, MAGENTA)
    s.table(
        170,
        270,
        [280, 230, 310],
        [["timer", "claimed_by", "window_start"], ["catalog-owed-steps", "pod-2", "05:40:44"]],
        tones={(1, 1): "lit", (1, 2): "lit"},
        row_h=58,
    )
    return s


def _windows() -> Scene:
    s = Scene(410)
    ran = (0, 1, 2, 1, 2)
    for i in range(5):
        s.text(325 + i * 175, 50, f"05:40:{42 + 2 * i}", 21, anchor="middle", weight=600, color=MUTED)
    for pod in range(3):
        y = 80 + pod * 100
        s.text(200, y + 47, f"pod-{pod + 1}", 23, weight=600, anchor="end")
        for i, winner in enumerate(ran):
            if winner == pod:
                s.box(245 + i * 175, y, 160, 78, "ran", tone="full", size=22)
            else:
                s.line((311 + i * 175, y + 39), (339 + i * 175, y + 39))
    return s


KEY = ["key", "state", "planned_versions", "status", "body"]


def _key(step: int) -> Scene:
    s = Scene(430)
    state, planned, status, body = {
        1: ("in_progress", "{}", "", ""),
        2: ("done", "{2}", "200", '{"version": 2, …}'),
        3: ("in_progress", "{2}", "", ""),
    }[step]
    lit = {1: [1], 2: [3, 4], 3: [2]}[step]
    s.table(130, 30, [90, 180, 230, 120, 280], [KEY, ["k7", state, planned, status, body]], tones={(1, column): "lit" for column in lit}, row_h=64)
    job = s.person(180, 300, "the same again", icon="workflow", tone="lit", size=92)
    if step == 1:
        s.arrow([job.right, (310, 300), (310, 158)], tone="lit", head=False)
        s.cross(310, 176, 44)
        s.text(370, 312, "409", 36, weight=600)
        s.text(455, 311, "an attempt that has not finished", 23, color=MUTED)
    elif step == 2:
        s.arrow([(890, 158), (890, 300), job.right], tone="lit")
        s.text(550, 280, "200, version 2", 26, weight=600, color=MAGENTA, anchor="middle")
    else:
        page = s.page(450, 220, 130, 160, "2", "key: k7", tone="lit", size=34)
        s.arrow([job.right, page.left], "is k7 there?", tone="lit")
        s.arrow([page.right, (770, 300)], tone="lit")
        s.text(790, 298, "200, version 2", 26, weight=600, color=MAGENTA)
        s.text(790, 330, "and nothing is written", 21, color=MUTED)
    return s


def _rollout() -> Scene:
    s = Scene(440)
    s.text(20, 78, "pods", 23, weight=600, color=MUTED)
    s.box(130, 30, 325, 76, "old image", tone="plain", size=21)
    s.box(465, 30, 365, 76, "old image, new schema", tone="lit", size=21)
    s.box(660, 130, 480, 76, "new image", tone="plain", size=21)
    s.text(20, 288, "Job", 23, weight=600, color=MUTED)
    s.box(330, 240, 130, 76, "migrate", tone="full", size=21)
    s.text(20, 394, "schema", 23, weight=600, color=MUTED)
    s.box(130, 350, 325, 66, "0049", tone="faint", size=22)
    s.box(465, 350, 675, 66, "0050", size=22)
    return s


def _floor() -> Scene:
    s = Scene(420)
    s.line((60, 260), (1100, 260), width=3)
    spots = (
        (150, "0031", "too old", "no"),
        (370, "0032", "the floor", ""),
        (690, "0049", "rolled back", "yes"),
        (850, "0050", "the schema", "yes"),
        (1010, "0051", "waits", "wait"),
    )
    for x, revision, words, verdict in spots:
        floor = revision == "0032"
        here = revision == "0050"
        s.front.append(f'<circle cx="{x}" cy="260" r="{15 if floor or here else 9}" fill="{MAGENTA if floor else INK if here else MUTED}"/>')
        s.text(x, 312, revision, 24, weight=600, anchor="middle", color=MAGENTA if floor else INK)
        s.text(x, 344, words, 20, anchor="middle", color=MAGENTA if floor else MUTED, weight=600 if floor or here else 400)
        if verdict:
            s.box(x - 60, 90, 120, 90, "image", tone="faint" if verdict != "yes" else "plain", size=21)
            if verdict == "yes":
                s.check(x + 60, 90, 38)
            elif verdict == "no":
                s.cross(x + 60, 90, 38)
            else:
                s.front.append(f'<circle cx="{x + 60}" cy="90" r="20" fill="{WHITE}"/>')
                s.icon(x + 60, 90, "clock", 36, INK)
    return s


def _queue() -> Scene:
    s = Scene(400)
    s.disk(20, 75, 180, 210, "provenance", tone="plain")
    s.box(240, 115, 200, 140, "a long read", "holds the table", size=21)
    s.box(480, 115, 240, 140, "ALTER TABLE", "waits", tone="full", size=23)
    for i in range(4):
        s.person(795 + i * 98, 185, "", tone="plain", size=80)
    s.brace(755, 1129, 275, "readers, and they wait too", color=INK)
    s.brace(480, 720, 275, "10 seconds at most", color=MAGENTA)
    return s


def _login() -> Scene:
    s = Scene(460)
    minute, left = 9.0, 180
    for i in range(4):
        s.box(left + 15 * i * minute, 20 + i * 58, 60 * minute, 48, f"login {i + 1}", tone="lit" if i == 1 else "plain", size=20)
        s.box(left + (2 + 15 * i) * minute, 300, 15 * minute - 6, 60, f"on login {i + 1}", tone="lit" if i == 1 else "plain", size=19)
    s.text(20, 50, "logins", 22, weight=600, color=MUTED)
    s.text(20, 324, "one place in\nthe pool", 20, weight=600, color=MUTED)
    s.line((left, 390), (left + 105 * minute, 390))
    for at in range(0, 106, 15):
        s.line((left + at * minute, 384), (left + at * minute, 396))
        s.text(left + at * minute, 424, f"{at}", 20, anchor="middle", color=MUTED)
    s.text(20, 424, "minutes", 20, color=MUTED)
    return s


def _role() -> Scene:
    s = Scene(420)
    s.box(40, 130, 230, 150, "maintenance", "deletes files", icon="brush-cleaning", tone="plain")
    table = s.table(690, 90, [230, 200], [["name", "…segments"], ["dropped_at", "29 Dec 05:39"], ["deadline", "5 Jan 05:39"]], row_h=60)
    s.arrow([(table.x, 165), (270, 165)], "SELECT")
    s.arrow([(270, 245), (640, 245)], "UPDATE", tone="dark", head=False)
    s.cross(652, 245, 44)
    s.text(690, 330, "42501 permission denied", 24, weight=600)
    return s


def _backup() -> Scene:
    s = Scene(430)
    s.text(280, 40, "Friday's database", 23, weight=600, anchor="middle")
    s.table(40, 110, [160, 320], [["name", "…segments"], ["dropped_at", ""], ["claimed_path", "research/fec0a5d8-…"]], tones={(2, 1): "lit"}, row_h=62)
    s.text(900, 40, "Monday's buckets", 23, weight=600, anchor="middle")
    s.bucket(690, 90, 420, 240)
    for i, n in enumerate((1, 2, 3)):
        s.page(735 + i * 118, 125, 98, 120, str(n), tone="gone", size=32)
    s.arrow([(520, 265), (700, 265)], tone="lit", head=False)
    s.cross(705, 265, 44)
    s.text(900, 385, "destroyed on Sunday", 21, color=MUTED, anchor="middle")
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("database", "No database,\nno table door"),
        ("clock", "A dead request\ncan hold a table\n15 minutes"),
        ("refresh-cw", "A timer's work\nmay run twice"),
        ("copy", "Two stores,\ntwo backups,\none moment"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 100, name, 96, MAGENTA)
        s.text(x, 210, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"overview": _overview, "children": _children, "inside": _inside, "locks": _locks, "found": _found, "lease": _lease, "lock": _lock}
    singles |= {"windows": _windows, "rollout": _rollout, "floor": _floor, "queue": _queue, "login": _login, "role": _role, "backup": _backup}
    singles |= {"limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"10-{name}.svg")
    film(out, "10-two-steps", 2, lambda step: _race(step, asked=False))
    film(out, "10-one-step", 2, lambda step: _race(step, asked=True))
    for name, frames, frame in (("drop", 4, _drop), ("rename", 2, _rename), ("key", 3, _key)):
        film(out, f"10-{name}", frames, frame)
