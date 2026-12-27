"""The diagrams of deck 1, `01-a-governed-lakehouse.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, MAGENTA, MUTED, NEUTRAL, Diagram, Message, Span, sequence, timeline


def _box(d: Diagram, x: float, y: float, w: float, title: str, sub: str, *, strong: bool = False, outside: bool = False) -> None:
    """A component without an icon, 84 high, so that a full name of a Deployment fits."""
    border, fill = (MAGENTA, MAGENTA) if strong else (HAIR if outside else MAGENTA, "#ffffff")
    d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="84" rx="12" fill="{fill}" stroke="{border}" stroke-width="2.5"/>')
    d.fits(title, 22, 600, w - 20)
    d.fits(sub, 18, 400, w - 20)
    d.text(x + w / 2, y + 36, title, 22, weight=600, color="#ffffff" if strong else INK, middle=True)
    d.text(x + w / 2, y + 65, sub, 18, color="#ffffff" if strong else MUTED, middle=True)


def _platform(d: Diagram) -> None:
    """The bottom row: what the platform runs."""
    d.group(24, 526, 1552, 164, "Your platform's, named in the chart. OpenFGA alone can also be the chart's own", "server", outside=True)
    small, pitch = 238, 253
    for index, (title, sub) in enumerate(
        (
            ("Sign-in", "OpenID Connect"),
            ("OpenFGA", "who may do what"),
            ("Postgres", "the catalog's records"),
            ("S3 store", "every table's files"),
            ("NATS JetStream", "events and the queue"),
            ("OpenBao or Vault", "signing keys, logins"),
        )
    ):
        _box(d, 48 + index * pitch, 588, small, title, sub, outside=True)
    # The pipeline's own way to the store, between two Deployments.
    d.arrow([(638, 50), (955, 50), (955, 588 - GAP)], dashed=True)
    d.pill((955, 165), "rows and files: a session for one table")


def _components(path: Path) -> None:
    d = Diagram(1600, 700)
    w, step = 284, 306
    xs = [48 + index * step for index in range(5)]
    middles = [x + w / 2 for x in xs]
    _box(d, xs[0], 8, w, "A browser", "runs the console's code", outside=True)
    _box(d, xs[1], 8, w, "Your pipeline", "stock pylance or lancedb", outside=True)
    _box(d, xs[4], 8, w, "Files in git", "LakehouseProject and others", outside=True)
    d.back.append(f'<rect x="{xs[0]}" y="140" width="{xs[1] + w - xs[0]}" height="50" rx="12" fill="{NEUTRAL}"/>')
    d.text((xs[0] + xs[1] + w) / 2, 172, "The platform's Gateway:  /  and  /api/catalog/…", 20, weight=600, color=INK, middle=True)
    d.group(24, 232, 1552, 218, "")
    d.text(516, 266, "Sjöbod's Deployments: none keeps data", 20, weight=600)
    _box(d, xs[0], 288, w, "sjobod-console", ":3000, static files")
    _box(d, xs[1], 288, w, "sjobod-catalog", ":2333, every door", strong=True)
    _box(d, xs[2], 288, w, "sjobod-catalog-rows", ":2333, doors that move rows")
    _box(d, xs[3], 288, w, "…-maintenance-worker", "takes tables from a queue")
    _box(d, xs[4], 288, w, "sjobod-operator", "a Helm release of its own")
    for index in (0, 1):
        d.arrow([(middles[index], 92), (middles[index], 140 - GAP)])
        d.arrow([(middles[index], 190), (middles[index], 288 - GAP)])
    d.arrow([(middles[4], 92), (middles[4], 288 - GAP)])
    d.arrow([(xs[1] + w, 330), (xs[2] - GAP, 330)])
    under = middles[1] + 70
    d.arrow([(middles[4], 372), (middles[4], 418), (under, 418), (under, 372 + GAP)])
    d.arrow([(middles[3], 372), (middles[3], 418)], head=False)
    d.pill((1262, 418), "both through its doors")
    _platform(d)
    d.arrow([(xs[1] + 60, 372), (xs[1] + 60, 526 - GAP)])
    d.pill((xs[1] + 60, 488), "each pod as itself, with no shared key")
    d.save(path)


def _client_commit(path: Path) -> None:
    lanes = [
        ("The client", [Span(161, None, "puts 3 files, with its own session")]),
        ("The catalog", [Span(1.5, 59.8, "describe"), Span(66.4, 150.3, "version/list"), Span(167.5, 542.9, "version/create", strong=True)]),
        (
            "OpenFGA",
            [
                Span(24.5, None, "a batch"),
                Span(90.3, None, "metadata"),
                Span(193.2, None, "can_create_version"),
                Span(275.5, None, "can_write_data", below=True),
                Span(382.6, None, "can_read_data on the input"),
            ],
        ),
        ("The object store", [Span(226.6, None, "a detached copy, to be judged"), Span(485.9, None, "the manifest, If-None-Match: *")]),
        ("Postgres", [Span(391, 432.9, "author"), Span(532, None, "provenance and event")]),
        ("NATS", [Span(536.7, None, "publish")]),
    ]
    timeline(path, lanes, [(0, "0 ms"), (100, "100"), (200, "200"), (300, "300"), (400, "400"), (500, "500"), (560, "560")], lane_height=78)


def _table_states(path: Path) -> None:
    d = Diagram(1600, 300)
    d.state(40, 20, 300, "live", "a name, a claimed_path", strong=True)
    d.state(660, 20, 320, "in the trash", "with a deadline")
    d.state(1260, 20, 300, "gone", "no undrop any more", end=True)
    d.state(1260, 206, 300, "bytes deleted", "no file is left", end=True)
    d.arrow([(340, 38), (660 - GAP, 38)], "drop: can_drop")
    d.arrow([(660, 78), (340 + GAP, 78)], "undrop", at=(500, 78))
    d.arrow([(980, 57), (1260 - GAP, 57)], "the deadline passes")
    d.arrow([(190, 94), (190, 243), (1260 - GAP, 243)], "drop with purge=true: also asks can_skip_recovery_window", at=(720, 243))
    d.arrow([(1410, 94), (1410, 206 - GAP)], "trashPurge, daily", at=(1410, 146))
    d.save(path)


def _traced_write(path: Path) -> None:
    actors = [
        ("Job", "workflow", True), ("Catalog", "door-open", False), ("OpenFGA", "shield-check", True),
        ("Postgres", "database", True), ("S3 store", "archive", True), ("NATS", "radio", True),
    ]  # fmt: skip
    rows = [
        "Decides",
        Message("Job", "Catalog", "POST …/insert, a run"),
        Message("Catalog", "OpenFGA", "can_write_data, output"),
        Message("Catalog", "OpenFGA", "can_read_data, input"),
        "Commits",
        Message("Catalog", "S3 store", "PUT the rows, then the transaction"),
        Message("Catalog", "S3 store", "PUT the manifest, If-None-Match: *", strong=True),
        "Records and announces",
        Message("Catalog", "Postgres", "who, which run, from what"),
        Message("Catalog", "NATS", "publish on lineage.events.v1"),
        Message("Catalog", "Job", '200 {"version": 3}', reply=True),
    ]
    sequence(path, actors, rows, row_height=48)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _components(out / "01-components.svg")
    _traced_write(out / "01-traced-write.svg")
    _client_commit(out / "01-client-commit.svg")
    _table_states(out / "01-table-states.svg")
