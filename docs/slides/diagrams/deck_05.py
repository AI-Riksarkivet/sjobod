"""The diagrams of deck 5, `05-a-write-end-to-end.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, Message, Span, sequence, timeline


def _one_append(path: Path) -> None:
    actors = [
        ("Client", "workflow", True), ("OpenFGA", "shield-check", True), ("Catalog", "door-open", False),
        ("Postgres", "database", True), ("S3 store", "archive", True), ("NATS", "radio", True),
    ]  # fmt: skip
    rows = [
        "Judged: nothing has been written yet",
        Message("Client", "Catalog", "POST …/insert?mode=append, Arrow stream"),
        Message("Catalog", "OpenFGA", "can_write_data?"),
        Message("Catalog", "OpenFGA", "can_read_data?"),
        Message("Catalog", "Postgres", "commit_turns"),
        "Filed, then committed",
        Message("Catalog", "Postgres", "commit_pending"),
        Message("Catalog", "S3 store", "PUT data/….lance, _transactions/….txn"),
        Message("Catalog", "S3 store", "PUT ….manifest, If-None-Match: *", strong=True),
        "Followed up: version 3 already counts",
        Message("Catalog", "Postgres", "files, author"),
        Message("Catalog", "Postgres", "provenance, event"),
        Message("Catalog", "NATS", "publish lineage.events.v1"),
        Message("Catalog", "Client", '200 {"version": 3}', reply=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _two_steps(path: Path) -> None:
    d = Diagram(1600, 470)
    d.group(24, 8, 1010, 454, "What the catalog writes, and no reader sees", "files")
    d.group(1058, 8, 518, 454, "What a reader sees", "eye")
    d.card(60, 68, 440, "data/1111….lance", "the new rows", "files")
    d.card(60, 200, 440, "_transactions/3-….txn", "operation and sjobod.*", "scroll-text")
    d.card(60, 332, 440, "d9906….manifest", "detached, judged here", "scale")
    d.card(574, 332, 424, "d1327….manifest", "a copy that says version 4", "copy")
    d.card(1094, 332, 446, "1844…1611.manifest", "version 4", "git-commit-horizontal", strong=True)
    d.arrow([(280, 164), (280, 200 - GAP)])
    d.arrow([(280, 296), (280, 332 - GAP)])
    d.arrow([(500, 380), (574 - GAP, 380)])
    d.arrow([(998, 380), (1094 - GAP, 380)])
    d.pill((1046, 300), "copy, If-None-Match: *")
    d.save(path)


def _race(path: Path) -> None:
    lanes = [
        ("Writer A", [Span(107, 137, "plan"), Span(148, 264, "detach, judge, record"), Span(304, 326, "", strong=True)]),
        (
            "Writer B",
            [
                Span(108, 138, "plan"),
                Span(150, 287, "detach, judge, record"),
                Span(325, 341, "", bad=True),
                Span(345, 428, "discard"),
                Span(462, 555, "plan again on v5"),
                Span(572, 587, "", strong=True),
            ],
        ),
        ("The turn of main", [Span(440, 604, "held by B", strong=True)]),
        ("In the store", [Span(326, None, "version 5"), Span(587, None, "version 6")]),
    ]
    timeline(path, lanes, [(100, "100 ms"), (200, "200"), (300, "300"), (400, "400"), (500, "500"), (620, "620 ms")], lane_height=96)


def _reconciler(path: Path) -> None:
    d = Diagram(1600, 400)
    d.back.append('<rect x="60" y="150" width="1480" height="16" rx="8" fill="#e4d9dd"/>')
    d.back.append('<rect x="430" y="150" width="830" height="16" rx="8" fill="#b44b6f"/>')
    for x, version, seen in ((130, "v1", ""), (300, "v2", ""), (520, "v3", "ok"), (700, "v4", "ok"), (900, "v5", "lost"), (1110, "v6", "ok"), (1390, "v7", "")):
        color = "#a3243b" if seen == "lost" else "#b44b6f" if seen else "#b3a7ab"
        d.front.append(f'<circle cx="{x}" cy="158" r="17" fill="#ffffff" stroke="{color}" stroke-width="5"/>')
        d.text(x, 212, version, 22, weight=600, middle=True)
    d.text(215, 252, "older than the horizon,", 20, middle=True)
    d.text(215, 280, "24 h: not looked at", 20, middle=True)
    d.text(610, 252, "a row in sjobod.provenance:", 20, middle=True)
    d.text(610, 280, "announced", 20, middle=True)
    d.text(900, 252, "no row:", 20, weight=600, color="#a3243b", middle=True)
    d.text(900, 280, "announce it", 20, weight=600, color="#a3243b", middle=True)
    d.text(1390, 252, "younger than the grace,", 20, middle=True)
    d.text(1390, 280, "10 min: still on its way", 20, middle=True)
    d.arrow([(700, 60), (700, 134)])
    d.pill((700, 44), "mark: nothing left to announce up to here")
    d.arrow([(1260, 60), (1260, 144)])
    d.pill((1260, 44), "store's clock less the grace")
    d.arrow([(430, 350), (430, 172)])
    d.pill((430, 366), "store's clock less the horizon")
    d.save(path)


def _states(path: Path) -> None:
    d = Diagram(1600, 440)
    d.state(60, 150, 300, "intended", "written before the change", strong=True)
    d.state(660, 150, 300, "owed", "the change is made")
    d.state(1240, 150, 300, "sent", "settled_at is set", end=True)
    d.state(1240, 330, 300, "refused", "a bad signature, too large", bad=True)
    d.state(60, 330, 300, "no row", "the change never came", end=True)
    d.arrow([(360, 187), (660 - GAP, 187)], "the request, after its change")
    d.arrow([(960, 187), (1240 - GAP, 187)], "the bus took it")
    d.arrow([(210, 224), (210, 330 - GAP)])
    d.pill((210, 276), "relay: evidence says no")
    d.arrow([(210, 150), (210, 60), (810, 60), (810, 150 - GAP)], "relay, after 15 min: evidence says yes")
    d.arrow([(810, 224), (810, 367), (1240 - GAP, 367)], "never will take it", at=(1010, 367))
    d.save(path)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _one_append(out / "05-one-append.svg")
    _two_steps(out / "05-two-steps.svg")
    _race(out / "05-race.svg")
    _reconciler(out / "05-reconciler.svg")
    _states(out / "05-states.svg")
