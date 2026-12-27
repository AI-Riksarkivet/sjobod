"""The diagrams of deck 11, `11-installed-from-git.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


def _the_rule(path: Path) -> None:
    d = Diagram(1600, 380)
    d.group(24, 16, 340, 348, "Your git", "git-branch", outside=True)
    d.card(48, 76, 292, "Values", "for the chart", "file-text", outside=True)
    d.card(48, 236, 292, "Tenant files", "the projects", "files", outside=True)
    d.tall(464, 101, 260, "Argo CD", "compares, applies,\nand looks again", "refresh-cw", outside=True)
    d.group(844, 16, 732, 348, "Your cluster", "server", outside=True)
    d.card(868, 76, 300, "Pods, routes", "from the chart", "boxes")
    d.card(868, 236, 300, "Tenants", "as resources", "files", outside=True)
    d.card(1252, 236, 300, "The operator", "watches them", "refresh-cw")
    d.card(1252, 76, 300, "The catalog", "projects, grants", "door-open", strong=True)
    d.arrow([(364, 204), (464 - GAP, 204)])
    d.arrow([(724, 124), (868 - GAP, 124)], "applies", (784, 124))
    d.arrow([(724, 284), (868 - GAP, 284)], "applies", (784, 284))
    d.arrow([(1168, 284), (1252 - GAP, 284)])
    d.arrow([(1402, 236), (1402, 172 + GAP)], "makes them", (1402, 208))
    d.save(path)


def _who_brings_what(path: Path) -> None:
    d = Diagram(1600, 520)
    d.group(24, 8, 1552, 176, "The chart brings", "warehouse")
    w = (1552 - 48 - 3 * 24) / 4
    for index, (title, sub, name) in enumerate(
        (
            ("Four workloads", "catalog, console …", "boxes"),
            ("Routes", "what is public", "globe"),
            ("Network rules", "who may dial whom", "lock"),
            ("Jobs", "prepare the estate", "list-checks"),
        )
    ):
        d.card(48 + index * (w + 24), 64, w, title, sub, name, strong=index == 0)
    d.group(24, 224, 1552, 288, "Your platform brings", "server", outside=True)
    for index, (title, sub, name) in enumerate(
        (
            ("Postgres", "the records", "database"),
            ("S3 store", "the files", "archive"),
            ("NATS", "the events", "radio"),
            ("OpenFGA", "may they", "shield-check"),
            ("Secret store", "OpenBao, Vault", "key-round"),
            ("Sign-in", "who is this", "fingerprint"),
            ("Gateway", "the way in", "door-open"),
            ("Telemetry", "metrics and logs", "activity"),
        )
    ):
        d.card(48 + index % 4 * (w + 24), 280 + index // 4 * 112, w, title, sub, name, outside=True)
    d.pill((800, 204), "named by address")
    d.save(path)


def _the_pods(path: Path) -> None:
    d = Diagram(1600, 450)
    d.group(24, 16, 1080, 418, "The lakehouse's release", "warehouse")
    d.card(56, 92, 440, "Catalog, for rows", "same image, more memory", "table-2")
    d.card(632, 92, 440, "Catalog", "answers every request", "door-open", strong=True)
    d.card(56, 300, 440, "Console", "hands out the website", "layout-dashboard")
    d.card(632, 300, 440, "Maintenance", "cleans up", "brush-cleaning")
    d.group(1200, 16, 376, 210, "A release of its own", "refresh-cw")
    d.card(1224, 92, 328, "Operator", "one works, one waits", "refresh-cw")
    d.arrow([(632, 140), (496 + GAP, 140)], "rows", (566, 140))
    d.arrow([(852, 300), (852, 188 + GAP)], "asks at its doors", (852, 246))
    d.arrow([(1224, 140), (1072 + GAP, 140)], "asks too", (1152, 140))
    d.save(path)


def _routes(path: Path) -> None:
    d = Diagram(1500, 440)
    d.tall(24, 112, 260, "A browser", "or a pipeline", "globe", outside=True)
    d.tall(424, 112, 280, "Gateway", "your platform's,\nwith the certificate", "door-open", outside=True)
    d.group(868, 16, 608, 408, "Sjöbod", "warehouse")
    d.card(964, 80, 480, "Catalog", "under /api/catalog", "door-open", strong=True)
    d.card(964, 192, 480, "Console", "everything else", "layout-dashboard")
    d.card(964, 304, 480, "Rows, maintenance", "no route at all", "lock", bad=True)
    d.arrow([(284, 215), (424 - GAP, 215)], "https", (350, 215))
    d.arrow([(704, 240), (964 - GAP, 240)], "/", (812, 240))
    d.arrow([(704, 180), (748, 180), (748, 128), (964 - GAP, 128)], "/api/…", (812, 128))
    d.save(path)


def _jobs(path: Path) -> None:
    steps(
        path,
        {
            "Migration Job": ("database", False),
            "Model Job": ("shield-check", False),
            "Stream Job": ("radio", False),
            "Retire Job": ("trash-2", False),
            "Catalog pod": ("door-open", False),
            "Postgres": ("database", True),
            "OpenFGA": ("shield-check", True),
            "NATS": ("radio", True),
        },
        (
            ("Migration Job", "Postgres", "brings the tables to the shape this image needs, all of it or nothing"),
            ("Model Job", "OpenFGA", "writes the rules for who may do what, from the same image"),
            ("Stream Job", "NATS", "declares the streams the events lie in and who reads them"),
            ("Catalog pod", "Postgres", "has waited all along: starts when the tables have that shape"),
            ("Retire Job", "NATS", "after all else, removes readers git no longer names"),
        ),
    )


def _the_estates_grants(path: Path) -> None:
    steps(
        path,
        {
            "You": ("user", True),
            "Argo CD": ("refresh-cw", True),
            "Catalog": ("door-open", False),
            "OpenFGA": ("shield-check", True),
        },
        (
            ("You", "Argo CD", "commit a new administrator in the values: dex~bob in place of dex~alice"),
            ("Argo CD", "Catalog", "renders the list to a file the running pods can already see"),
            ("Catalog", "Catalog", "one of its pods compares the file with what stands, every minute"),
            ("Catalog", "OpenFGA", "gives dex~bob the role, and only then takes it from dex~alice"),
            ("Catalog", "Catalog", "leaves alone what people were granted at a door"),
        ),
    )


def _the_operator(path: Path) -> None:
    d = Diagram(1450, 510)
    d.group(24, 16, 480, 478, "Tenant files, in the cluster", "files", outside=True)
    for index, (title, sub, name) in enumerate(
        (
            ("Project", "people and storage", "folder"),
            ("Warehouse", "a bucket", "warehouse"),
            ("Role", "a group of people", "users"),
            ("Grant", "who may do what", "key-round"),
        )
    ):
        d.card(48, 64 + index * 106, 432, title, sub, name, outside=True)
    d.tall(664, 150, 300, "The operator", "reads the files,\nkeeps no state", "refresh-cw", strong=True)
    d.tall(1124, 150, 300, "The catalog", "makes and\nchanges them", "door-open")
    d.arrow([(504, 222), (664 - GAP, 222)], "watches", (582, 222))
    d.arrow([(664, 292), (504 + GAP, 292)], "status", (584, 292), dashed=True)
    d.arrow([(964, 253), (1124 - GAP, 253)], "its doors", (1040, 253))
    d.save(path)


def _reconcile(path: Path) -> None:
    steps(
        path,
        {
            "The operator": ("refresh-cw", False),
            "The catalog": ("door-open", False),
            "The file": ("file-text", True),
        },
        (
            ("The file", "The operator", "is new or changed, or five minutes or so have passed"),
            ("The operator", "The operator", "may this namespace declare the id research? If not: stop, and say so"),
            ("The operator", "The catalog", "reads the project, and creates it if there is none"),
            ("The operator", "The file", "writes down what differed, if it had once been right"),
            ("The operator", "The catalog", "corrects it: gives what is missing, then takes what is too much"),
            ("The operator", "The file", "marks it Ready"),
        ),
    )


def _a_name_not_a_password(path: Path) -> None:
    d = Diagram(1600, 480)
    d.tall(24, 130, 280, "Kubernetes", "signs what each\npod is called", "server", outside=True)
    d.tall(448, 130, 300, "A pod", "holds short-lived\ntokens", "boxes", strong=True)
    d.arrow([(304, 233), (448 - GAP, 233)], "10 min", (374, 233))
    d.arrow([(748, 233), (860, 233)], head=False)
    d.arrow([(860, 64), (860, 408)], head=False)
    for index, (title, sub, name) in enumerate(
        (
            ("Secret store", "its token says sjobod-openbao", "key-round"),
            ("S3 store", "its token says sjobod-object-store", "archive"),
            ("Bus", "its token says sjobod-bus", "radio"),
            ("OpenFGA", "its token says sjobod-openfga", "shield-check"),
        )
    ):
        y = 16 + index * 112
        if 0 < index < 3:
            d.arrow([(860, y + 48), (960 - GAP, y + 48)])
        elif index:
            d.arrow([(860, 408), (960 - GAP, 408)])
        else:
            d.arrow([(860, 64), (960 - GAP, 64)])
        d.card(960, y, 616, title, sub, name, outside=True)
    d.save(path)


def _to_each_service(path: Path) -> None:
    steps(
        path,
        {
            "Catalog pod": ("door-open", False),
            "Secret store": ("key-round", True),
            "S3 store": ("archive", True),
            "Secrets Operator": ("refresh-cw", True),
            "Postgres": ("database", True),
        },
        (
            ("Catalog pod", "Secret store", "logs in with its token, and reads the signing key it may read into memory"),
            ("Catalog pod", "S3 store", "exchanges another token for a session of one hour"),
            ("Secrets Operator", "Secret store", "asks, as the catalog, for a new database login every 15 minutes"),
            ("Secret store", "Postgres", "makes the login, and removes it after one hour"),
            ("Catalog pod", "Postgres", "connects with the newest login, read from a file"),
        ),
    )


def _bus_session(path: Path) -> None:
    steps(
        path,
        {
            "Catalog pod": ("door-open", False),
            "NATS": ("radio", True),
            "The signer": ("key-round", True),
            "Kubernetes": ("server", True),
        },
        (
            ("Catalog pod", "NATS", "encrypts the connection first, then shows its token and says it is catalog"),
            ("NATS", "The signer", "asks: is this pod who it says?"),
            ("The signer", "Kubernetes", "has the token checked by the cluster that signed it"),
            ("The signer", "NATS", "grants a session of five minutes at most"),
            ("NATS", "Catalog pod", "lets it send and read what the row for catalog lists, and nothing else"),
        ),
    )


def _the_network(path: Path) -> None:
    d = Diagram(1600, 500)
    d.group(24, 16, 460, 468, "In", "globe", outside=True)
    d.card(48, 84, 412, "The Gateway", "or any other pod", "door-open", outside=True)
    d.group(580, 16, 440, 468, "Sjöbod", "warehouse")
    d.card(604, 84, 392, "Catalog", "port 2333", "door-open", strong=True)
    d.card(604, 228, 392, "Maintenance", "nobody dials it", "brush-cleaning")
    d.card(604, 372, 392, "Console", "port 3000, dials nobody", "layout-dashboard")
    d.group(1116, 16, 460, 468, "Out, to these addresses", "server", outside=True)
    d.card(1140, 84, 412, "OpenFGA, sign-in", "the catalog alone", "shield-check", outside=True)
    d.card(1140, 228, 412, "Postgres, S3, NATS …", "both of them", "database", outside=True)
    d.card(1140, 372, 412, "Anything else", "refused", "ban", bad=True)
    d.arrow([(460, 132), (604 - GAP, 132)])
    d.arrow([(254, 180), (254, 420), (604 - GAP, 420)])
    d.arrow([(996, 114), (1140 - GAP, 114)])
    d.arrow([(996, 156), (1068, 156), (1068, 258), (1140 - GAP, 258)])
    d.arrow([(996, 290), (1140 - GAP, 290)])
    d.save(path)


def _an_upgrade(path: Path) -> None:
    steps(
        path,
        {
            "You": ("user", True),
            "Migration Job": ("database", False),
            "Old pods": ("clock", False),
            "New pod": ("door-open", False),
            "Postgres": ("database", True),
        },
        (
            ("You", "Migration Job", "commit the new version, and Argo CD starts it all together"),
            ("Migration Job", "Postgres", "applies every pending change in one transaction"),
            ("Old pods", "Old pods", "go on serving: a change must keep the previous image right"),
            ("New pod", "Postgres", "waits until the tables are new enough for it"),
            ("New pod", "Old pods", "is ready, and only then does an old one stop"),
        ),
    )


def _a_laptop(path: Path) -> None:
    d = Diagram(1600, 470)
    d.card(500, 16, 600, "The chart", "one for both, with other values", "warehouse", strong=True)
    for x, label, services in (
        (
            24,
            "In production: your platform's",
            (
                ("Postgres", "with backups", "database"),
                ("S3 store", "your own", "archive"),
                ("Sign-in", "your people", "fingerprint"),
                ("Secret store", "OpenBao, Vault", "key-round"),
            ),
        ),
        (
            816,
            "On your machine: small stand-ins",
            (
                ("Postgres", "one server", "database"),
                ("RustFS", "one server", "archive"),
                ("Dex", "a few made-up people", "fingerprint"),
                ("OpenBao", "one server", "key-round"),
            ),
        ),
    ):
        d.group(x, 176, 760, 278, label, "server", outside=True)
        for index, (title, sub, name) in enumerate(services):
            d.card(x + 24 + index % 2 * 364, 232 + index // 2 * 108, 348, title, sub, name, outside=True)
    d.arrow([(500, 64), (404, 64), (404, 176 - GAP)])
    d.arrow([(1100, 64), (1196, 64), (1196, 176 - GAP)])
    d.save(path)


def _follow_an_install(path: Path) -> None:
    steps(
        path,
        {
            "The script": ("file-code", False),
            "Argo CD": ("refresh-cw", True),
            "Cluster": ("server", True),
            "Catalog": ("door-open", False),
            "OpenFGA": ("shield-check", True),
        },
        (
            ("The script", "Cluster", "starts from nothing, and puts in the stand-ins and Argo CD"),
            ("The script", "Argo CD", "hands it one Application: this chart, these values"),
            ("Argo CD", "Cluster", "applies it, until it reports Synced and Healthy and every pod is ready"),
            ("The script", "Argo CD", "changes three values, and touches nothing else"),
            ("Argo CD", "Cluster", "replaces the catalog's pods and runs the stream Job again"),
            ("Catalog", "OpenFGA", "takes back the role of maintenance that the new values no longer declare"),
        ),
    )


def draw(out: Path) -> None:
    """Write every diagram of the deck into `out`."""
    _the_rule(out / "11-rule.svg")
    _who_brings_what(out / "11-who-brings.svg")
    _the_pods(out / "11-pods.svg")
    _routes(out / "11-routes.svg")
    _jobs(out / "11-jobs.svg")
    _the_estates_grants(out / "11-grants.svg")
    _the_operator(out / "11-operator.svg")
    _reconcile(out / "11-reconcile.svg")
    _a_name_not_a_password(out / "11-identity.svg")
    _to_each_service(out / "11-services.svg")
    _bus_session(out / "11-bus.svg")
    _the_network(out / "11-network.svg")
    _an_upgrade(out / "11-upgrade.svg")
    _a_laptop(out / "11-laptop.svg")
    _follow_an_install(out / "11-follow.svg")
