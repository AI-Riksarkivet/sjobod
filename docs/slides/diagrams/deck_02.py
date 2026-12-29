"""The drawings of deck 2: bring your own pipeline."""

from collections.abc import Sequence
from pathlib import Path

from svgkit import FAINT, INK, LINE, MAGENTA, MUTED, Scene, Spot, film


def _loop(step: int) -> Scene:
    s = Scene(480)
    feed = s.envelope(100, 56.3, 100, tone="lit" if step == 1 else "plain")
    recordings = s.page(920, 24, 100, 130, "2", tone="lit" if step == 2 else "plain", size=36)
    segments = s.page(920, 320, 100, 130, "3", tone={1: "gone", 2: "gone", 3: "lit"}.get(step, "plain"), size=36)
    place = s.page(100, 320, 100, 130, "5" if step == 4 else "4", tone="lit" if step == 4 else "plain", size=36)
    s.person(572, 225, "your job", icon="workflow", size=80)
    for x, y, name, anchor in (
        (150, 36, "feed: event 5", "middle"),
        (1036, 95, "recordings", "start"),
        (1036, 391, "segments", "start"),
        (84, 391, "place", "end"),
    ):
        s.text(x, y, name, 20, weight=600, color=MUTED, anchor=anchor)
    stretches = (
        (place.top, feed.bottom, 176, 243, "GET …/commit-events?since=4", "start"),
        (feed.right, recordings.left, 560, 68, "lance.dataset(…, version=2)", "middle"),
        (recordings.bottom, segments.top, 944, 243, "merge_insert_into_table(…)", "end"),
        (segments.left, place.right, 560, 424, "save(5)", "middle"),
    )
    for number, (a, b, x, y, call, anchor) in enumerate(stretches, 1):
        now = number == step
        s.arrow([a, b], tone="lit" if now else "plain")
        s.text(x, y, call, 20, mono=True, anchor=anchor, color=INK if now else FAINT)
    return s


def _tape(s: Scene, y: float, tones: Sequence[str], first: int, *, x: float = 150, apart: float = 175) -> list[Spot]:
    """Events in the order of the feed, each with its number under it."""
    spots = []
    for i, tone in enumerate(tones):
        spots.append(s.envelope(x + i * apart, y, 110, tone=tone))
        s.text(x + i * apart + 55, y + 106, str(first + i), 24, weight=600, anchor="middle", color=FAINT if tone in {"gone", "faint"} else INK)
    return spots


def _cursor() -> Scene:
    s = Scene(400)
    _tape(s, 90, ("lit", "lit", "gone", "gone", "gone"), 5)
    s.brace(500, 960, 70, "each names a table the job may not see", below=False)
    s.arrow([(117, 270), (1000, 270)], tone="lit")
    s.text(117, 316, "since=4", 22, mono=True, anchor="middle")
    s.text(1000, 316, '"cursor": 9', 22, mono=True, anchor="middle")
    return s


def _latest() -> Scene:
    s = Scene(470)
    for y, call, read, good in ((20, "lance.dataset(…)", "3", False), (260, "lance.dataset(…, version=2)", "2", True)):
        s.text(20, y + 96, call, 21, mono=True, color=INK)
        page = s.page(470, y, 130, 160, read, "recordings", tone="lit" if good else "plain", size=40)
        out = s.page(860, y, 200, 160, "segments", "inputs: version 2", tone="lit" if good else "plain")
        s.arrow([page.right, out.left], "rows", tone="lit" if good else "plain")
        if good:
            s.check(1060, y + 160, 42)
        else:
            s.cross(1060, y + 160, 42)
    s.text(1060, 226, "untrue", 21, weight=600, anchor="middle")
    return s


def _changed() -> Scene:
    s = Scene(420)
    rows = (("id", "station", "seconds", "_row_last_updated_at_version"), ("1", "pier", "5.5", "1"), ("2", "pier", "9.5", "1"), ("3", "pier", "1.5", "2"))
    s.table(130, 20, (110, 190, 190, 410), rows, tones={1: "faint", 2: "faint", 3: "lit"}, row_h=62)
    s.code(259, 330, ['filter="_row_last_updated_at_version = 2"'], size=26)
    return s


def _same_id() -> Scene:
    s = Scene(440)
    s.envelope(40, 137, 130, tone="plain")
    s.text(105, 262, "81a56baa-…", 20, weight=600, anchor="middle", color=MUTED)
    sums = s.box(300, 135, 330, 90, "uuid5(JOB, event_id)", tone="full", size=24)
    run = s.pill(830, 180, "4c6c333d-…", tone="lit", size=26, w=230)
    s.arrow([(170, 180), sums.left])
    s.arrow([sums.right, run.left], tone="lit")
    for y, header in ((50, "x-sjobod-run-id"), (330, "Idempotency-Key")):
        s.arrow([run.top if y < 180 else run.bottom, (830, y + 22 if y < 180 else y - 26)], tone="lit")
        s.text(830, y + 6, header, 24, mono=True, anchor="middle")
    return s


def _back() -> Scene:
    s = Scene(440)
    rows = (("segment", "start_s"), ("2-1", "4.0"), ("2-2", "8.0"), ("3-0", "0.0"))
    s.table(20, 100, (120, 110), rows, tones={3: "lit"}, row_h=54)
    segments = s.page(370, 209, 130, 160, "3", "segments", size=40)
    run = s.box(620, 229, 250, 120, "split-recordings", "run 4c6c333d-…", icon="workflow", size=20)
    recordings = s.page(990, 209, 130, 160, "2", "recordings", tone="lit", size=40)
    s.arrow([(250, 289), segments.left], tone="lit")
    s.arrow([segments.right, run.left], tone="lit")
    s.arrow([run.right, recordings.left], tone="lit")
    for x, name in ((560, "sjobod.run_id"), (930, "sjobod.inputs")):
        s.text(x, 170, name, 20, mono=True, anchor="middle")
        s.line((x, 182), (x, 278), color=LINE, dashed=True)
    return s


STEPS = ("ask", "read", "write", "save")


def _life(s: Scene, y: float, name: str, done: int, *, lit: int = 0) -> None:
    """One life of the job: the steps it got through, and the others not."""
    s.text(20, y + 8, name, 22, weight=600)
    s.line((210, y), (860, y), width=3)
    for i, step in enumerate(STEPS, 1):
        x, there = 230 + (i - 1) * 200, i <= done
        fill = MAGENTA if i == lit else MUTED if there else "#ffffff"
        s.front.append(f'<circle cx="{x}" cy="{y}" r="{16 if i == lit else 11}" fill="{fill}" stroke="{MUTED if there else LINE}" stroke-width="2"/>')
        s.text(x, y + 48, step, 23, weight=600, anchor="middle", color=MAGENTA if i == lit else INK if there else FAINT)


def _crash(step: int) -> Scene:
    s = Scene(470)
    _life(s, 110, "first run", 3, lit=3 if step == 1 else 0)
    s.cross(730, 110, 50)
    if step > 1:
        _life(s, 330, "restarted", 1 if step == 2 else 4, lit=1 if step == 2 else 3)
    if step == 2:
        s.text(230, 270, "since=4", 21, mono=True, anchor="middle")
    if step == 3:
        s.text(630, 270, "the first answer: version 3", 21, weight=600, anchor="middle")
    s.page(985, 30, 130, 160, "3", "6 rows", tone="lit" if step == 1 else "plain", size=40)
    s.text(1050, 222, "segments", 20, weight=600, anchor="middle", color=MUTED)
    s.page(1000, 270, 100, 122, "6" if step == 3 else "4", tone="lit" if step == 2 else "plain", size=36)
    s.text(1050, 424, "place", 20, weight=600, anchor="middle", color=MUTED)
    return s


def _first() -> Scene:
    s = Scene(440)
    for y, name, one, two in ((40, "place last", "write", "save"), (260, "place first", "save", "write")):
        lost = one == "save"
        s.text(20, y + 58, name, 24, weight=600, color=MAGENTA if lost else INK)
        a = s.box(210, y, 180, 100, one, tone="plain", size=24)
        b = s.box(520, y, 180, 100, two, tone="gone", size=24)
        s.arrow([a.right, b.left], head=False)
        s.cross(455, y + 50, 50)
        s.arrow([b.right, (800, y + 50)], tone="lit" if lost else "plain")
        s.text(820, y + 58, "nobody writes it, ever" if lost else "written once more", 24, weight=600, color=MAGENTA if lost else INK)
    return s


def _two_keys() -> Scene:
    s = Scene(430)
    s.text(20, 88, "Idempotency-Key", 21, mono=True)
    s.box(330, 40, 330, 80, "answers, writes nothing", tone="plain", size=21)
    s.text(20, 218, 'on=["segment"]', 21, mono=True)
    s.path("M342,170 H1080 L1130,210 L1080,250 H342 Q330,250 330,238 V182 Q330,170 342,170 Z", "lit")
    s.text(700, 218, "writes again, over the same rows", 23, weight=600, anchor="middle", backed=True)
    s.axis(325, {330: "the write", 660: "24 hours"}, start=330, end=1130)
    return s


def _other_rows() -> Scene:
    s = Scene(430)
    for y, when, start, tone in ((30, "first try", "0.0", "plain"), (240, "second try", "0.2", "lit")):
        s.text(30, y + 22, when, 20, weight=600, color=MUTED)
        s.table(30, y + 38, (130, 130), (("segment", "start_s"), ("3-0", start)), tones={(1, 1): tone}, row_h=50)
        s.arrow([(290, y + 113), (640, y + 113)], "key 4c6c333d-…", tone=tone)
    s.box(640, 70, 180, 340, "catalog", icon="door-open", tone="full")
    s.text(850, 151, "200", 30, weight=600)
    s.check(935, 141, 38)
    s.text(850, 361, "400", 30, weight=600)
    s.cross(935, 351, 38)
    s.text(850, 397, "was used for\na different request", 20, color=MUTED)
    return s


AGAIN = (("401", "token expired"), ("409, code 14", "somebody is at work"), ("429", "too many at once"), ("500, 503", "something broke"))
STOP = (("400", "wrong request"), ("403", "no grant"), ("404", "not there, for you"), ("413", "over 256 MiB"), ("507", "bucket full"))


def _answers(step: int) -> Scene:
    s = Scene(450)
    s.zone(10, 10, 1140, 200, "send it again, with the same key", tone="lit" if step == 1 else "faint")
    s.zone(10, 240, 1140, 200, "stop, and tell somebody", tone="lit" if step == 2 else "faint")
    for lane, answers, y, on in ((1, AGAIN, 105, "lit"), (2, STOP, 335, "dark")):
        apart = 1140 / len(answers)
        for i, (status, why) in enumerate(answers):
            x = 10 + apart * (i + 0.5)
            s.pill(x, y, status, tone=on if lane == step else "faint", size=24)
            s.text(x, y + 60, why, 20, anchor="middle", color=INK if lane == step else FAINT)
    return s


def _workers(step: int) -> Scene:
    s = Scene(480)
    s.bucket(20, 200, 1120, 250)
    writing = "lit" if step == 1 else "plain"
    for w in range(4):
        x = 125 + w * 185
        worker = s.person(x, 50, "", icon="workflow", tone=writing if step == 1 else "faint", size=70)
        s.arrow([worker.bottom, (x, 232)], tone=writing if step == 1 else "faint")
        for f in range(3):
            s.page(x - 82 + f * 56, 235, 50, 66, "", tone=writing)
    s.page(860, 235, 100, 124, "1", tone="faint", size=34)
    s.page(990, 235, 100, 124, "2", tone="gone" if step == 1 else "lit", size=34)
    one = s.person(1040, 50, "", icon="git-commit-horizontal", tone="faint" if step == 1 else "full", size=70)
    if step == 1:
        s.text(402, 360, "write_fragments(rows, table)", 21, mono=True, anchor="middle")
    else:
        s.arrow([one.bottom, (1040, 235)], tone="lit")
        s.text(1022, 150, "commit(…, Append(files))", 20, mono=True, anchor="end", color=INK)
        s.arrow([(1040, 359), (1040, 420), (402, 420), (402, 378)], "names", tone="lit")
        s.brace(43, 762, 324, "12 files, 10 million rows", color=MAGENTA)
    return s


def _alike(step: int) -> Scene:
    s = Scene(450)
    for y, what, landed in ((30, "the answer\nwas lost", True), (250, "the commit\nwas refused", False)):
        s.text(20, y + 74, what, 23, weight=600)
        s.box(250, y + 20, 380, 120, "OSError", "may or may not have been applied", tone="lit" if step == 1 else "faint", size=26)
        if step == 1:
            s.page(830, y, 150, 160, "?", tone="gone", size=44)
            s.arrow([(630, y + 80), (830, y + 80)], dashed=True)
        else:
            s.arrow([(630, y + 80), (830, y + 80)], "same uuid?", tone="lit")
            s.page(830, y, 150, 160, "2" if landed else "", "7c2c4e2f-…" if landed else "none has it", tone="lit" if landed else "gone", size=40)
            s.text(1010, y + 74, "it landed" if landed else "it did not:\nread the log", 21, weight=600, color=MAGENTA if landed else INK)
    return s


def _credential(step: int) -> Scene:
    s = Scene(450)
    at = [60 + i * 240 for i in range(5)]
    s.code(60, 10, ["lance.dataset(location, storage_options=copied)" if step == 1 else "lance.dataset(namespace_client=catalog, table_id=SEGMENTS)"], size=23)
    s.box(at[0], 90, at[4] - at[0], 66, "the job writes files", tone="plain", size=21)
    s.box(at[0], 190, 234, 80, "key 1", icon="key-round", tone="lit")
    if step == 1:
        s.cross(at[1] + 20, 230, 50)
        s.text(at[1] + 64, 238, "the store refuses every request from here", 22, weight=600)
    else:
        for i in (1, 2, 3):
            s.box(at[i], 190, 234, 80, f"key {i + 1}", icon="key-round", tone="lit")
    s.axis(325, {at[0]: "0", at[1]: "15 min", at[2]: "30", at[3]: "45", at[4]: "60"}, start=60, end=1020)
    if step == 2:
        s.check(at[4] + 60, 123, 46)
    return s


def _reset() -> Scene:
    s = Scene(460)
    _tape(s, 40, ("gone", "gone", "plain", "plain", "plain"), 3)
    s.text(60, 95, "feed", 22, weight=600, color=MUTED, anchor="middle")
    s.brace(150, 435, 172, "older than 7 days")
    s.text(790, 200, '"reset": true', 24, mono=True, anchor="middle", color=MAGENTA)
    s.text(60, 368, "table", 22, weight=600, color=MUTED, anchor="middle")
    s.arrow([(790, 216), (790, 280)], "", tone="lit")
    s.text(812, 254, "rebuild()", 21, mono=True)
    rows = (("id", "station", "seconds"), ("1", "pier", "5.5"), ("2", "pier", "9.5"), ("3", "pier", "1.5"))
    s.table(150, 280, (210, 300, 300), rows, tones={1: "lit", 2: "lit", 3: "lit"})
    return s


def _order() -> Scene:
    s = Scene(470)
    for y, one, two, good in ((90, "take the place", "read the table", True), (330, "read the table", "take the place", False)):
        s.line((288, y), (396, y), width=3)
        s.line((474, y), (582, y), width=3)
        s.pill(170, y, one, size=21, w=230)
        s.pill(700, y, two, size=21, w=230)
        s.envelope(398, y - 24.4, 74, tone="lit")
        s.text(435, y + 58, "a commit lands", 20, anchor="middle", color=MUTED)
        if good:
            s.check(900, y, 44)
        else:
            s.cross(900, y, 44)
        s.text(940, y + 8, "done twice" if good else "never seen", 23, weight=600, color=INK)
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("clock", "It starts\nno job"),
        ("circle-help", "It cannot tell if\nthe run is true"),
        ("table-2", "One commit is\none table"),
        ("eye", "It never says what\nit left out"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"cursor": _cursor, "latest": _latest, "changed": _changed, "same-id": _same_id, "back": _back, "first": _first, "two-keys": _two_keys}
    singles |= {"other-rows": _other_rows, "reset": _reset, "order": _order, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"02-{name}.svg")
    for name, frames, frame in (
        ("loop", 4, _loop),
        ("crash", 3, _crash),
        ("answers", 2, _answers),
        ("workers", 2, _workers),
        ("alike", 2, _alike),
        ("credential", 2, _credential),
    ):
        film(out, f"02-{name}", frames, frame)
