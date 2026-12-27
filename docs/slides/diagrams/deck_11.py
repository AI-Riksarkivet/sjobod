"""The diagrams of deck 11, `11-installed-from-git.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, Message, Span, bars, sequence, timeline


def _kinds(path: Path) -> None:
    rows = [
        ("NetworkPolicy", 17, "17"),
        ("ServiceAccount", 7, "7"),
        ("ConfigMap", 6, "6"),
        ("Deployment", 4, "4: catalog, catalog-rows, maintenance-worker, console"),
        ("Job", 4, "4: schema, authorization model, two for the streams"),
        ("PodDisruptionBudget", 4, "4"),
        ("Service", 3, "3"),
        ("for External Secrets", 5, "5: 1 SecretStore, 2 VaultDynamicSecret, 2 ExternalSecret"),
        ("others", 5, "5: 2 HTTPRoute, 2 autoscalers, 1 ClusterRoleBinding"),
    ]
    bars(path, rows, strong=0, name_w=330, width=1500)


def _roll(path: Path) -> None:
    actors = [
        ("Argo CD", "git-branch", True),
        ("Kubernetes", "boxes", True),
        ("Migration Job", "database", False),
        ("New pod", "server", False),
        ("Old pod", "server", False),
    ]
    rows: list[Message | str] = [
        "One sync applies it all",
        Message("Argo CD", "Kubernetes", "render of the commit"),
        Message("Kubernetes", "Migration Job", "start"),
        Message("Kubernetes", "New pod", "init container: catalog.schema wait"),
        "The new pod waits, the old one serves",
        Message("New pod", "New pod", "schema behind", "asks every 2 s, for 600 s at most"),
        Message("Migration Job", "Migration Job", "0049 to 0050", "one transaction, one lock", strong=True),
        Message("New pod", "New pod", "schema fits: start"),
        "Then the old one goes",
        Message("New pod", "Kubernetes", "/readyz 200", reply=True),
        Message("Kubernetes", "Old pod", "stop, after the new pod is ready"),
    ]
    sequence(path, actors, rows, row_height=50)


def _tokens(path: Path) -> None:
    actors = [
        ("Catalog pod", "server", False),
        ("OpenBao", "lock", True),
        ("Object store", "archive", True),
        ("OpenFGA", "scale", True),
        ("Bus", "radio", True),
    ]
    rows: list[Message | str] = [
        "aud sjobod-openbao",
        Message("Catalog pod", "OpenBao", "log in as a role"),
        Message("OpenBao", "Catalog pod", "store token, 15 min", reply=True),
        Message("Catalog pod", "OpenBao", "read signing key"),
        "aud sjobod-object-store",
        Message("Catalog pod", "Object store", "AssumeRoleWithWebIdentity"),
        Message("Object store", "Catalog pod", "S3 session, 3600 s", reply=True),
        "aud sjobod-openfga",
        Message("Catalog pod", "OpenFGA", "the token itself, on every request"),
        "aud sjobod-bus",
        Message("Catalog pod", "Bus", "the token in CONNECT, after the TLS handshake"),
        Message("Bus", "Catalog pod", "session, 300 s", reply=True),
    ]
    sequence(path, actors, rows, row_height=46)


def _database_login(path: Path) -> None:
    lanes = [
        ("Login A may log in", [Span(0, 3600, "3600 s, then Postgres refuses it", strong=True)]),
        ("The pod's file holds A", [Span(0, 1020, "900 s + 120 s")]),
        ("A connection on A", [Span(1020, 1920, "at most 900 s")]),
        ("Its last request", [Span(1920, 2220, "300 s")]),
        ("Left over", [Span(2220, 3600, "1380 s to spare")]),
    ]
    timeline(path, lanes, [(0, "0"), (1020, "1020"), (1920, "1920"), (2220, "2220"), (3600, "3600 s")], lane_height=64)


def _route(path: Path) -> None:
    d = Diagram(1600, 380)
    d.card(24, 142, 250, "Browser", "or any client", "globe", outside=True)
    d.card(380, 142, 340, "Gateway", "the platform's, ends TLS", "door-open", outside=True)
    d.group(850, 8, 726, 364, "The release's namespace", "boxes")
    d.card(890, 66, 300, "catalog :2333", "checks the token", "database", strong=True)
    d.card(1246, 66, 300, "catalog-rows", "from catalog only", "table-2")
    d.card(890, 242, 300, "console :3000", "static files", "layout-dashboard")
    d.arrow([(274, 190), (380 - GAP, 190)], "https")
    d.arrow([(720, 172), (786, 172), (786, 114), (890 - GAP, 114)])
    d.arrow([(720, 208), (786, 208), (786, 290), (890 - GAP, 290)])
    d.arrow([(1190, 114), (1246 - GAP, 114)])
    d.halo(690, 118, "/api/catalog/v1", 20, middle=True, weight=600)
    d.halo(764, 262, "/", 22, middle=True, weight=600)
    d.save(path)


def _stopping(path: Path) -> None:
    lanes = [
        ("Kubernetes allows", [Span(0, 315, "terminationGracePeriodSeconds: 315")]),
        ("preStop", [Span(0, 5, "")]),
        ("The server drains", [Span(5, 305, "requests in flight finish, at most 300 s", strong=True)]),
        ("Clean up", [Span(305, 315, "")]),
        ("A request of 4 min", [Span(-20, 220, "is answered")]),
    ]
    timeline(path, lanes, [(-20, ""), (0, "0 s: stop"), (305, "305 s"), (340, "")], lane_height=72)


def _conditions(path: Path) -> None:
    d = Diagram(1600, 520)
    d.state(30, 200, 330, "Waiting", "NamespaceMissing")
    d.state(560, 200, 330, "Ready", "Declared", strong=True)
    d.state(1200, 200, 370, "Drifted", "Found, then Corrected", bad=True)
    d.state(560, 20, 330, "CatalogAnswered: no", "Ready keeps its answer")
    d.state(30, 410, 330, "Conflict", "another holds the id")
    d.state(560, 410, 330, "Refused", "the catalog said no", bad=True)
    d.state(1200, 410, 370, "Deleting", "the finalizer holds it", end=True)
    d.arrow([(360, 237), (560 - GAP, 237)], "it exists now")
    d.arrow([(890, 222), (1200 - GAP, 222)], "a recheck finds a gap")
    d.arrow([(1200, 254), (890 + GAP, 254)], "")
    d.halo(1045, 280, "put right", 19, middle=True)
    d.arrow([(690, 200), (690, 94 + GAP)])
    d.arrow([(760, 94), (760, 200 - GAP)])
    d.halo(620, 152, "outage", 19, middle=True)
    d.halo(840, 152, "answers again", 19, middle=True)
    d.arrow([(690, 410), (690, 274 + GAP)], dashed=True)
    d.halo(590, 346, "tried again", 19, middle=True)
    d.arrow([(360, 447), (460, 447), (460, 262), (560 - GAP, 262)], dashed=True)
    d.halo(370, 346, "the holder goes", 19, middle=True)
    d.arrow([(860, 274), (860, 340), (1385, 340), (1385, 410 - GAP)])
    d.halo(1110, 368, "kubectl delete, or gone from git", 19, middle=True)
    d.save(path)


def _drift(path: Path) -> None:
    lanes = [
        ("Alice", [Span(52.2, 52.6, "", bad=True)]),
        ("The operator reads", [Span(56.7, 56.95, "", strong=True)]),
        ("The operator grants", [Span(50.8, 51.1, ""), Span(56.95, 57.3, "", strong=True)]),
        ("The tuple in OpenFGA", [Span(50.9, 52.25, "stands"), Span(52.25, 56.95, "gone: the job may not write", bad=True), Span(56.95, 59, "stands")]),
    ]
    timeline(path, lanes, [(50.8, "50.8 s"), (52.25, "52.2 s: revoke"), (56.95, "56.9 s: put back"), (59, "")], lane_height=74)


def _delete(path: Path) -> None:
    actors = [("Bob", "user", True), ("Kubernetes", "boxes", True), ("Operator", "workflow", False), ("Catalog", "database", False)]
    rows: list[Message | str] = [
        Message("Bob", "Kubernetes", "delete the LakehouseGrant"),
        Message("Kubernetes", "Kubernetes", "marks it, keeps it", "finalizer sjobod.dev/grant"),
        Message("Kubernetes", "Operator", "deletionTimestamp is set"),
        Message("Operator", "Catalog", "POST …/access/revoke", strong=True),
        Message("Catalog", "Operator", "200", reply=True),
        Message("Operator", "Kubernetes", "remove the finalizer"),
        Message("Kubernetes", "Kubernetes", "the resource is gone"),
    ]
    sequence(path, actors, rows, row_height=50)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _kinds(out / "11-kinds.svg")
    _roll(out / "11-roll.svg")
    _tokens(out / "11-tokens.svg")
    _database_login(out / "11-database-login.svg")
    _route(out / "11-route.svg")
    _stopping(out / "11-stopping.svg")
    _conditions(out / "11-conditions.svg")
    _drift(out / "11-drift.svg")
    _delete(out / "11-delete.svg")
