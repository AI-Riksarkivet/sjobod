"""The drawings of deck 1: a governed lakehouse."""

from collections.abc import Mapping
from pathlib import Path

from svgkit import INK, MAGENTA, MUTED, Scene, film


def _problem() -> Scene:
    s = Scene(440)
    s.bucket(30, 60, 690, 320)
    for i, name in enumerate(("recordings", "recordings\n_2", "recordings\n_final", "recordings\n_final_2")):
        s.page(72 + i * 154, 110, 142, 180, name, tone="lit" if i == 3 else "plain", size=20)
    for i, question in enumerate(("Who made it?", "From what?", "Which one counts?")):
        s.icon(830, 100 + i * 105, "circle-help", 60, MAGENTA)
        s.text(880, 109 + i * 105, question, 28, weight=600)
    return s


def _map(tones: Mapping[str, str], *, versions: int = 3, joined: str = "job door bucket records event", carried: str = "the event") -> Scene:
    """The whole system, always at the same places. A part named in `tones` has that tone; a link is drawn to each part in `joined`."""
    s = Scene(470)
    tone = {"job": "plain", "door": "full", "bucket": "plain", "records": "plain", "event": "plain", "new": "plain"} | dict(tones)
    if "door" in joined:
        s.arrow([(122, 215), (270, 215)], "rows", tone=tone["job"])
    if "bucket" in joined:
        s.arrow([(460, 160), (604, 160)], tone=tone["new"] if tone["new"] == "lit" else tone["bucket"])
    if "records" in joined:
        s.arrow([(365, 305), (365, 365), (640, 365)], tone=tone["records"])
    if "event" in joined:
        s.arrow([(840, 365), (990, 365)], tone=tone["event"])
    s.person(76, 215, "your job", icon="workflow", tone=tone["job"], size=92)
    s.box(270, 125, 190, 180, "catalog", icon="door-open", tone=tone["door"])
    s.bucket(600, 30, 372, 200, "your bucket", tone=tone["bucket"])
    for n in (1, 2, 3):
        kind = tone["bucket"] if n < 3 else tone["new"] if versions == 3 else "gone"
        s.page(640 + (n - 1) * 104, 52, 88, 110, str(n), tone=kind, size=30)
    s.disk(640, 285, 200, 160, "Postgres", "who, from what", tone=tone["records"])
    s.envelope(990, 325.4, 120, tone=tone["event"])
    s.text(1050, 438, carried, 20, weight=600, anchor="middle", color=MUTED)
    return s


def _whole() -> Scene:
    return _map({})


def _jobs() -> Scene:
    s = Scene(440)
    door = s.box(640, 130, 200, 180, "catalog", icon="door-open", tone="full")
    for i, (name, image) in enumerate((("a notebook", "book-open"), ("a nightly pipeline", "workflow"), ("a training run", "server"))):
        box = s.box(30, 25 + i * 145, 300, 100, name, icon=image, tone="lit")
        middle = box.right[1]
        s.arrow([box.right, door.left] if i == 1 else [box.right, (485, middle), (485, 220)], tone="lit", head=i == 1)
    s.bucket(950, 135, 190, 175)
    s.page(995, 160, 100, 122, "table", size=22)
    s.arrow([door.right, (954, 220)])
    return s


def _files() -> Scene:
    s = Scene(460)
    s.bucket(210, 10, 900, 440)
    s.text(20, 105, "versions", 23, weight=600, color=MUTED)
    s.text(20, 345, "rows", 23, weight=600, color=MUTED)
    one, two = s.page(330, 35, 110, 126, "1", size=36), s.page(700, 35, 110, 126, "2", tone="lit", size=36)
    s.page(950, 35, 110, 126, "3", tone="gone", size=36)
    old = s.page(290, 270, 190, 130, "2 recordings", size=21)
    new = s.page(660, 270, 190, 130, "1 recording", tone="lit", size=21)
    s.arrow([one.bottom, old.top])
    s.arrow([(700, 150), (470, 270)], tone="lit")
    s.arrow([two.bottom, new.top], tone="lit")
    return s


def _swap(step: int) -> Scene:
    s = Scene(450)
    sound = step == 1
    s.text(20, 38, "research$bronze$recordings" if sound else "research$bronze$photos", 22, weight=600, color=MUTED)
    rows = [["id", "station" if sound else "camera", "audio" if sound else "photo"], ["1", "pier", ""], ["2", "pier", ""]]
    s.table(20, 62, [60, 120, 250], rows, row_h=112, tones={(0, 2): "lit", (1, 2): "lit", (2, 2): "lit"})
    for top in (174, 286):
        if sound:
            heights = (8, 18, 30, 14, 36, 24, 40, 12, 28, 34, 16, 26, 10, 20, 6) if top == 174 else (6, 12, 34, 40, 22, 10, 26, 38, 18, 30, 8, 14, 32, 20, 8)
            s.path(" ".join(f"M{222 + i * 15},{top + 56 - h} V{top + 56 + h}" for i, h in enumerate(heights)), "lit", width=5, fill="none")
        else:
            s.path(f"M252,{top + 12} H398 V{top + 100} H252 Z", "lit", fill="#ffffff")
            peak = 300 if top == 174 else 345
            s.path(f"M252,{top + 100} L{peak},{top + 44} L{peak + 26},{top + 74} L{peak + 40},{top + 60} L398,{top + 100} Z", "lit")
            s.path(f"M{620 - peak - 8},{top + 32} a8,8 0 1 0 16,0 a8,8 0 1 0 -16,0", "lit")
    door = s.box(570, 135, 180, 180, "catalog", icon="door-open", tone="full")
    s.arrow([(450, 225), door.left], tone="lit")
    s.arrow([door.right, (850, 225)])
    s.page(885, 62, 80, 98, "1", size=30)
    s.text(1000, 119, "version 1", 22, weight=600)
    s.icon(925, 225, "user", 56)
    s.text(1000, 232, "dex~alice", 22, weight=600)
    s.envelope(880, 305, 90, tone="plain")
    s.text(1000, 342, "one event", 22, weight=600)
    return s


def _append(step: int) -> Scene:
    if step == 1:
        s = _map({"job": "lit", "bucket": "faint", "records": "faint", "event": "faint"}, versions=2)
        s.text(365, 62, "May Alice write here?\nMust a run be named?", 21, weight=600, color=MAGENTA, anchor="middle")
        return s
    if step == 2:
        return _map({"bucket": "faint", "new": "lit", "records": "faint", "event": "faint", "door": "full"})
    return _map({"bucket": "faint", "new": "faint", "records": "lit", "event": "lit", "door": "full"})


def _two() -> Scene:
    s = Scene(440)
    s.box(480, 20, 210, 400, "catalog", icon="door-open", tone="full")
    alice, bob = s.person(80, 110, "Alice", tone="lit", size=88), s.person(80, 310, "Bob", tone="other", size=88)
    s.arrow([alice.right, (480, 110)], "append to recordings", tone="lit")
    s.arrow([bob.right, (480, 310)], "append to recordings", tone="other")
    s.bucket(870, 20, 240, 190)
    s.page(937, 42, 106, 130, "3", tone="lit", size=36)
    s.arrow([(690, 110), (874, 110)], tone="lit")
    s.check(690, 110, 42)
    s.cross(480, 310, 46)
    s.text(300, 365, "403 can_write_data required", 20, weight=600, anchor="middle")
    return s


def _key() -> Scene:
    s = Scene(460)
    door = s.box(20, 140, 180, 180, "catalog", icon="door-open")
    job = s.person(490, 230, "your job", icon="workflow", size=96)
    s.arrow([door.right, job.left], tone="lit")
    s.icon(320, 180, "key-round", 60, MAGENTA)
    s.text(320, 270, "15 minutes", 22, weight=600, color=MAGENTA, anchor="middle")
    s.bucket(690, 10, 450, 440)
    for i, name in enumerate(("recordings", "segments", "photos")):
        box = s.box(765, 40 + i * 135, 300, 110, name, tone="lit" if i == 1 else "faint")
        if i == 1:
            s.arrow([job.right, box.left], tone="lit")
            s.check(box.x + box.w, box.y, 38)
        else:
            s.icon(box.x + box.w - 36, box.centre[1], "lock", 34)
    return s


def _lineage(step: int) -> Scene:
    s = Scene(430)
    chains = ((("recordings", "segments", "words"), ("split-recordings", "count-words"), 90), (("photos", "captions"), ("caption-photos",), 330))
    for row, (tables, runs, y) in enumerate(chains):
        asked = step == 2
        for i, name in enumerate(tables):
            tone = ("plain" if step == 1 else "faint") if row or not asked else "dark" if i == 0 else "lit"
            s.box(20 + i * 460, y - 60, 200, 120, name, icon="table-2", tone=tone)
        for i, run in enumerate(runs):
            quiet = "faint" if row else "plain"
            tone = "lit" if step == 1 else quiet
            line = "lit" if asked and not row else "faint" if asked else "plain"
            pill = s.pill(350 + i * 460, y, run, tone=tone, w=190, size=19)
            s.arrow([(220 + i * 460, y), pill.left], tone=line, head=False)
            s.arrow([pill.right, (480 + i * 460, y)], tone=line)
    if step == 2:
        s.cross(26, 34, 44)
    return s


def _feed() -> Scene:
    s = Scene(450)
    for i, n in enumerate(range(39, 44)):
        new = n > 41
        x = 50 + i * 150 + (60 if new else 0)
        s.envelope(x, 60, 104, tone="lit" if new else "faint")
        s.text(x + 52, 164, str(n), 26, weight=600, anchor="middle", color=INK if new else MUTED)
    s.line((479, 35), (479, 180), color=INK, width=3)
    s.brace(50, 454, 192, "already read")
    follower = s.box(520, 300, 250, 110, "your scheduler", icon="clock", tone="lit", size=20)
    s.arrow([follower.top, (645, 185)], "since=41", tone="lit")
    job = s.person(1010, 355, "your next job", icon="workflow", size=92)
    s.arrow([follower.right, job.left], "starts", tone="lit")
    return s


def _whose() -> Scene:
    s = Scene(490)
    s.zone(10, 5, 1140, 220, "Sjöbod", tone="lit")
    for i, (name, image) in enumerate(
        (("catalog", "door-open"), ("console", "layout-dashboard"), ("maintenance", "brush-cleaning"), ("operator", "git-branch"))
    ):
        s.box(40 + i * 275, 55, 255, 140, name, icon=image, tone="full" if i == 0 else "lit")
    s.zone(10, 260, 1140, 220, "your platform")
    under = (("S3 store", "archive"), ("Postgres", "database"), ("OpenFGA", "scale"), ("sign-in", "fingerprint"), ("NATS", "send"), ("secret store", "lock"))
    for i, (name, image) in enumerate(under):
        s.box(40 + i * 182, 310, 170, 140, name, icon=image, size=21)
    return s


def _dark(step: int) -> Scene:
    if step == 1:
        s = _map({"new": "lit", "event": "gone"}, joined="job door bucket records", carried="NATS")
        s.cross(1110, 325, 46)
        for i in range(2):
            s.envelope(880, 300 + i * 58, 70, tone="lit")
        s.text(915, 438, "waiting", 20, weight=600, anchor="middle", color=MAGENTA)
        return s
    if step == 2:
        s = _map({"door": "plain", "bucket": "faint", "new": "faint", "records": "dark", "event": "faint"}, joined="job door")
        s.cross(840, 300, 46)
        s.cross(270, 215, 46)
        s.text(196, 270, "503", 26, weight=600, anchor="middle")
        return s
    s = _map({"door": "dark", "bucket": "lit", "new": "lit", "records": "faint", "event": "faint"}, joined="")
    s.cross(460, 125, 46)
    return s


def _outside() -> Scene:
    s = Scene(470)
    s.zone(620, 10, 530, 450, "the lakehouse", tone="plain")
    s.zone(5, 10, 455, 300, "yours")
    things = (("compute", "server"), ("scheduler", "clock"), ("ingest", "folder"), ("SQL engine", "search"))
    for i, (name, image) in enumerate(things):
        s.box(25 + i % 2 * 215, 50 + i // 2 * 126, 200, 120, name, icon=image, tone="lit")
    s.box(530, 140, 180, 320, "catalog", icon="door-open", tone="full")
    s.page(20, 330, 120, 130, "Iceberg", size=21)
    s.page(160, 330, 120, 130, "Delta", size=21)
    s.arrow([(460, 232), (530, 232)], tone="lit")
    s.arrow([(280, 395), (530, 395)], tone="dark")
    s.cross(530, 395, 46)
    s.text(400, 435, "400", 24, weight=600, anchor="middle")
    s.bucket(820, 122, 270, 220)
    s.page(885, 147, 140, 160, "Lance", size=24)
    s.arrow([(710, 232), (826, 232)])
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"problem": _problem, "whole": _whole, "jobs": _jobs, "files": _files, "two": _two, "key": _key, "feed": _feed}
    singles |= {"whose": _whose, "outside": _outside}
    for name, scene in singles.items():
        scene().save(out / f"01-{name}.svg")
    for name, frames, frame in (("swap", 2, _swap), ("append", 3, _append), ("lineage", 2, _lineage), ("dark", 3, _dark)):
        film(out, f"01-{name}", frames, frame)
