"""The diagrams of deck 13, `13-the-console-and-the-code.md`."""

from pathlib import Path

from svgkit import GAP, Diagram, steps


def _no_server(path: Path) -> None:
    d = Diagram(1500, 420)
    d.tall(24, 107, 300, "Your browser", "the whole app\nruns here", "globe", outside=True)
    d.tall(464, 107, 280, "Gateway", "one address", "door-open", outside=True)
    d.card(940, 16, 536, "Console's pod", "hands out files, knows nobody", "files", strong=True)
    d.card(940, 162, 536, "Catalog", "checks your token, each time", "door-open")
    d.card(940, 308, 536, "Sign-in", "a site of its own", "fingerprint", outside=True)
    d.arrow([(324, 200), (464 - GAP, 200)])
    d.arrow([(744, 160), (840, 160), (840, 64), (940 - GAP, 64)], "/", (840, 112))
    d.arrow([(744, 210), (940 - GAP, 210)], "/api/…", (840, 210))
    d.arrow([(174, 313), (174, 356), (940 - GAP, 356)], "to sign in", (556, 356), dashed=True)
    d.save(path)


def _sign_in(path: Path) -> None:
    steps(
        path,
        {
            "Your browser": ("globe", True),
            "Sign-in": ("fingerprint", True),
            "Catalog": ("door-open", False),
        },
        (
            ("Your browser", "Your browser", "makes up a secret, and keeps it for this one sign-in"),
            ("Your browser", "Sign-in", "goes there with a fingerprint of the secret; you type your password there"),
            ("Sign-in", "Your browser", "sends you back with a code that works once"),
            ("Your browser", "Sign-in", "trades the code and the secret itself for a token"),
            ("Your browser", "Catalog", "shows the token with every request"),
        ),
    )


def _the_design_system(path: Path) -> None:
    d = Diagram(1500, 330)
    d.group(24, 16, 420, 298, "The ui repository", "git-branch", outside=True)
    d.card(48, 76, 372, "@ui-kit/core", "buttons, tables, menus", "boxes", outside=True)
    d.card(48, 194, 372, "Colours and themes", "light and dark", "sparkles", outside=True)
    d.group(716, 16, 760, 298, "This repository", "git-branch")
    d.card(740, 135, 340, "One line", "names one commit", "git-commit-horizontal", strong=True)
    d.card(1148, 76, 304, "Pages", "built from them", "layout-dashboard")
    d.card(1148, 194, 304, "Shell", "menu and top bar", "layers")
    d.arrow([(444, 183), (740 - GAP, 183)], "compiled with ours", (578, 183))
    d.arrow([(1080, 165), (1114, 165), (1114, 124), (1148 - GAP, 124)])
    d.arrow([(1080, 201), (1114, 201), (1114, 242), (1148 - GAP, 242)])
    d.save(path)


def _pictures(path: Path) -> None:
    steps(
        path,
        {
            "One command": ("file-code", False),
            "The console": ("layout-dashboard", False),
            "A browser": ("globe", True),
            "Made-up catalog": ("book-open", False),
            "The docs": ("image", False),
        },
        (
            ("One command", "The console", "builds it as it is shipped"),
            ("One command", "Made-up catalog", "fills it with one story: a small project, one week"),
            ("A browser", "The console", "signs in as Alice and opens each page"),
            ("A browser", "The console", "waits for what the picture is about, or fails"),
            ("A browser", "The docs", "takes the picture, with the clock standing still"),
        ),
    )


def _three_planes(path: Path) -> None:
    d = Diagram(1500, 480)
    for index, (label, name, title, sub, card_icon, parts) in enumerate(
        (
            (
                "Python",
                "folder",
                "The lakehouse",
                "catalog, maintenance",
                "door-open",
                (("services/", "what runs", "server"), ("packages/", "what they share", "boxes")),
            ),
            (
                "TypeScript",
                "folder",
                "The console",
                "one website",
                "layout-dashboard",
                (("frontend/console", "the pages", "layers"), ("serve.ts", "hands them out", "files")),
            ),
            (
                "Go",
                "folder",
                "The operator",
                "what git declares",
                "refresh-cw",
                (("operator/", "one program", "file-code"), ("operator/charts", "how to install it", "file-text")),
            ),
        )
    ):
        x = 24 + index * 492
        d.group(x, 16, 468, 448, label, name)
        d.card(x + 24, 72, 420, title, sub, card_icon, strong=True)
        for row, (part, what, part_icon) in enumerate(parts):
            d.card(x + 24, 216 + row * 116, 420, part, what, part_icon)
        d.arrow([(x + 234, 168), (x + 234, 216 - GAP)])
    d.save(path)


def _the_contract(path: Path) -> None:
    d = Diagram(1500, 420)
    d.tall(24, 107, 300, "The catalog", "its routes and\ntheir types", "door-open")
    d.tall(480, 107, 320, "One document", "every request\nand answer", "file-code", strong=True)
    d.arrow([(324, 210), (480 - GAP, 210)], "generated", (400, 210))
    d.arrow([(800, 210), (900, 210)], head=False)
    d.arrow([(900, 64), (900, 356)], head=False)
    for y, title, sub, name, outside in (
        (16, "The console", "types, generated", "layout-dashboard", False),
        (162, "The operator", "a Go client, generated", "refresh-cw", False),
        (308, "Your program", "any language", "workflow", True),
    ):
        d.arrow([(900, y + 48), (980 - GAP, y + 48)])
        d.card(980, y, 496, title, sub, name, outside=outside)
    d.save(path)


def _the_python_plane(path: Path) -> None:
    d = Diagram(1500, 460)
    d.group(24, 16, 900, 428, "In the repository", "git-branch")
    d.card(56, 84, 400, "catalog", "the doors", "door-open")
    d.card(492, 84, 400, "maintenance", "the housekeeping", "brush-cleaning")
    d.card(56, 316, 836, "lakehouse, the library", "sign-in, store, events, records, errors", "boxes", strong=True)
    d.arrow([(256, 180), (256, 316 - GAP)], "imports", (256, 246))
    d.arrow([(692, 180), (692, 316 - GAP)], "imports", (692, 246))
    d.tall(1100, 124, 376, "One image", "started with one\ncommand or another", "archive")
    d.arrow([(924, 227), (1100 - GAP, 227)], "built into", (1010, 227))
    d.save(path)


def _the_factory(path: Path) -> None:
    d = Diagram(1500, 500)
    layers = (
        ("Not cached", "no answer is\nkept on the way", "ban"),
        ("Traced", "an id joins its\nlog lines", "activity"),
        ("Crash caught", "answered, not\ndropped", "circle-x"),
        ("Store is out", "said as it is:\ntry again", "archive"),
    )
    width = (1500 - 48 - 3 * 48) / 4
    d.row(16, layers, numbered=True)
    for index, (title, sub, name) in enumerate(
        (
            ("Deadline", "no request\nhangs for ever", "clock"),
            ("Size limit", "no body fills\nthe memory", "scale"),
            ("The door", "the service's\nown code", "door-open"),
        )
    ):
        x = 24 + index * (width + 48)
        d.tall(x, 278, width, title, sub, name, strong=index == 2, n=index + 5)
        if index:
            d.arrow([(x - 48, 381), (x - GAP, 381)])
    right, left = 24 + 3 * (width + 48) + width / 2, 24 + width / 2
    d.arrow([(right, 222), (right, 250), (left, 250), (left, 278 - GAP)])
    d.save(path)


def _real_things(path: Path) -> None:
    d = Diagram(1500, 460)
    d.tall(590, 127, 320, "The real app", "asked over HTTP", "door-open", strong=True)
    d.group(24, 16, 400, 428, "Real, on your machine", "circle-check")
    for index, (title, sub, name) in enumerate(
        (("Postgres", "a database a test", "database"), ("OpenFGA", "a store a test", "shield-check"), ("Lance", "real tables", "table-2"))
    ):
        d.card(48, 76 + index * 120, 352, title, sub, name)
    d.group(1076, 16, 400, 428, "Stand-ins", "circle-help", outside=True)
    for index, (title, sub, name) in enumerate(
        (("S3", "in memory", "archive"), ("Sign-in", "signs real tokens", "fingerprint"), ("The bus", "keeps what is sent", "radio"))
    ):
        d.card(1100, 76 + index * 120, 352, title, sub, name, outside=True)
    d.arrow([(590, 230), (424 + GAP, 230)])
    d.arrow([(910, 230), (1076 - GAP, 230)])
    d.save(path)


def _the_lanes(path: Path) -> None:
    d = Diagram(1500, 330)
    d.row(
        16,
        (
            ("Offline", "on your machine,\nno cluster", "list-checks"),
            ("Small stacks", "real store, bus,\nsign-in", "boxes"),
            ("A whole cluster", "install, use it,\nbreak things", "server"),
            ("At night", "image scans,\nslow waits", "clock"),
        ),
        numbered=True,
    )
    d.pill((612, 278), "on every push to main")
    d.arrow([(202, 262), (202, 278), (490, 278)], head=False)
    d.arrow([(930, 262), (930, 278), (734, 278)], head=False)
    d.save(path)


def _a_release(path: Path) -> None:
    steps(
        path,
        {
            "You": ("user", True),
            "The release": ("file-check", False),
            "Registry": ("archive", True),
            "Sigstore": ("fingerprint", True),
        },
        (
            ("You", "The release", "push the tag lakehouse-v1.2.3, and that starts it"),
            ("The release", "The release", "stops unless every check passed for this commit on main"),
            ("The release", "The release", "builds three images and scans them"),
            ("The release", "Registry", "pushes the images, each named by its content"),
            ("The release", "Sigstore", "signs them as this workflow at this tag, with no key to lose"),
            ("The release", "Registry", "pushes three charts that name those images, signed too"),
        ),
    )


def _follow_a_change(path: Path) -> None:
    steps(
        path,
        {
            "You": ("user", True),
            "The rules": ("shield-check", False),
            "The document": ("file-code", False),
            "The console": ("layout-dashboard", False),
            "The docs": ("book-open", False),
            "The tests": ("list-checks", False),
            "The estate": ("server", False),
        },
        (
            ("You", "The rules", "whoever sees something in a project now sees the project"),
            ("You", "The document", "one command writes it again, with the console's types"),
            ("You", "The console", "says to a guest that they see only what they were given"),
            ("You", "The docs", "the console's page, and decision 0240 with the reason"),
            ("You", "The tests", "4,893 offline, 360 in a browser, 39 on a cluster: all pass"),
            ("You", "The estate", "1,208 reads during the switch, each answered 200"),
        ),
    )


def draw(out: Path) -> None:
    """Write every diagram of the deck into `out`."""
    _no_server(out / "13-no-server.svg")
    _sign_in(out / "13-sign-in.svg")
    _the_design_system(out / "13-design-system.svg")
    _pictures(out / "13-pictures.svg")
    _three_planes(out / "13-planes.svg")
    _the_contract(out / "13-contract.svg")
    _the_python_plane(out / "13-python.svg")
    _the_factory(out / "13-factory.svg")
    _real_things(out / "13-real.svg")
    _the_lanes(out / "13-lanes.svg")
    _a_release(out / "13-release.svg")
    _follow_a_change(out / "13-follow.svg")
