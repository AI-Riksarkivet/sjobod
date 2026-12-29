"""The drawings of deck 13: the console and the code."""

from pathlib import Path

from svgkit import INK, MAGENTA, MUTED, Scene, bars, calls, film


def _clients() -> Scene:
    s = Scene(450)
    door = s.box(640, 125, 190, 190, "catalog", icon="door-open", tone="plain")
    console = s.box(40, 20, 300, 110, "the console", "in Alice's browser", icon="globe", tone="lit")
    job = s.box(40, 165, 300, 110, "a pipeline", "on its own compute", icon="workflow")
    operator = s.box(40, 310, 300, 110, "the operator", "a pod in the cluster", icon="refresh-cw")
    s.arrow([console.right, (490, 75), (490, 170), (640, 170)], tone="lit")
    s.arrow([job.right, door.left], "a token")
    s.arrow([operator.right, (490, 365), (490, 270), (640, 270)])
    s.bucket(930, 140, 210, 160)
    for i in range(2):
        s.page(958 + i * 80, 160, 70, 86, str(i + 1), tone="faint", size=26)
    s.arrow([door.right, (934, 220)])
    return s


def _no_server() -> Scene:
    s = Scene(450)
    browser = s.box(30, 110, 230, 230, "the page", "in Alice's browser", icon="globe", tone="lit")
    files = s.box(850, 20, 280, 110, "serve.ts", "files, and no login", icon="files")
    door = s.box(850, 320, 280, 110, "catalog", icon="door-open", tone="full")
    missing = s.box(440, 165, 260, 120, "a backend", "with everybody's tokens", tone="gone")
    s.cross(missing.x + missing.w, missing.y, 44)
    s.arrow([files.left, (145, 75), browser.top], "HTML, JavaScript, config.json")
    s.arrow([browser.bottom, (145, 375), door.left], "/api/*, with Alice's token", tone="lit")
    return s


def _stolen(step: int) -> Scene:
    s = Scene(480)
    issuer = s.box(40, 40, 220, 190, "issuer", icon="key-round")
    browser = s.box(900, 40, 220, 190, "Alice's browser", icon="globe", tone="lit" if step in {1, 4} else "plain", size=21)
    s.pill(1010, 268, "code_verifier", tone="lit" if step in {1, 4} else "plain", size=19)
    s.pill(180, 268, "code_challenge", size=19)
    s.person(580, 375, "Mallory", tone="dark" if step in {2, 3} else "faint", size=76)
    if step == 1:
        s.arrow([(browser.x, 135), (issuer.right[0], 135)], "SHA-256 of the code_verifier", tone="lit")
        return s
    s.page(642, 335, 76, 88, "code", tone="lit" if step == 2 else "plain" if step == 3 else "faint", size=20)
    if step == 2:
        s.arrow([(260, 100), (browser.x, 100)], "the code, in the address")
        s.arrow([(580, 100), (580, 330)], dashed=True, tone="lit")
    if step == 3:
        s.arrow([(542, 375), (66, 375), (66, 230)], "the code alone", tone="dark", at=(320, 375))
        s.cross(66, 230, 44)
        s.text(320, 425, "invalid_grant", 22, anchor="middle", mono=True)
    if step == 4:
        s.arrow([(browser.x, 95), (260, 95)], "the code and the code_verifier", tone="lit")
        s.arrow([(260, 175), (browser.x, 175)], "tokens", tone="lit")
    return s


def _memory(step: int) -> Scene:
    s = Scene(450)
    open_tab = step == 1
    tab = s.zone(30, 20, 720, 410, "the tab" if open_tab else "the tab, closed", tone="lit" if open_tab else "gone")
    tone, faded = ("lit", "plain") if open_tab else ("gone", "gone")
    s.text(65, 112, "memory", 22, weight=600, color=MAGENTA if open_tab else MUTED)
    for i, name in enumerate(("access token", "refresh token", "id token")):
        s.page(230 + i * 168, 72, 148, 150, name.replace(" ", "\n"), tone=tone, size=20)
    s.text(65, 330, "sessionStorage", 22, weight=600, color=MUTED)
    s.page(270, 262, 240, 130, "the bell's log", "Alice's own writes", tone=faded, size=20)
    s.text(970, 112, "localStorage", 22, weight=600, color=MUTED, anchor="middle")
    s.page(850, 142, 240, 150, "the workbench's\nlayout", tone="plain", size=20)
    s.text(970, 350, "no token", 22, weight=600, anchor="middle")
    if not open_tab:
        s.cross(tab.x + tab.w - 4, tab.y + 6, 44)
    return s


def _policy() -> Scene:
    s = Scene(450)
    mallory = s.person(75, 205, "Mallory", tone="dark", size=84)
    script = s.page(190, 145, 120, 120, "<script>", size=20, mono=False)
    page = s.box(470, 90, 230, 230, "the page", icon="globe", tone="lit")
    s.arrow([mallory.right, script.left], tone="dark", head=False)
    s.arrow([script.right, page.left], tone="dark")
    s.cross(page.x, 205, 46)
    s.text(395, 300, "not run", 22, weight=600, anchor="middle")
    s.text(585, 60, "Content-Security-Policy", 20, anchor="middle", mono=True)
    for y, name, sub, allowed in (
        (20, "its own origin", "the files and /api/*", True),
        (160, "the issuer", "from config.json", True),
        (300, "example.com", "", False),
    ):
        there = s.box(890, y, 240, 90, name, sub, tone="plain" if allowed else "gone", size=21)
        start = (700, 205 + (y - 160) * 0.35)
        if y == 160:
            start = (700, 205)
        s.arrow([start, there.left], tone="lit" if allowed else "dark")
        if allowed:
            s.check(there.x, y + 45, 34)
        else:
            s.cross(there.x, y + 45, 40)
    return s


def _renew() -> Scene:
    s = Scene(450)
    rows = (("GET /me", 80), ("GET /projects", 215), ("GET /events", 350))
    asks = [s.box(30, y - 45, 250, 90, name, "401", size=20) for name, y in rows]
    renewing = s.box(480, 35, 230, 360, "renewing", "one promise,\nshared", icon="refresh-cw", tone="full")
    issuer = s.box(930, 125, 200, 180, "issuer", icon="key-round")
    for ask in asks:
        s.arrow([ask.right, (renewing.x, ask.right[1])])
    s.arrow([(710, 185), (issuer.x, 185)], "refresh token", tone="lit")
    s.arrow([(issuer.x, 255), (710, 255)], "new tokens", tone="lit")
    return s


def _guard(step: int) -> Scene:
    s = Scene(450)
    bob = s.person(80, 130, "Bob", tone="other", size=88)
    page = s.box(420, 45, 270, 170, "/admin/events", "the console's guard", icon="ban", tone="plain" if step == 1 else "faint", size=21)
    door = s.box(900, 130, 220, 200, "catalog", icon="door-open", tone="faint" if step == 1 else "full")
    if step == 1:
        s.arrow([bob.right, page.left], "opens the page", tone="other")
        s.cross(page.x, 130, 44)
        s.text(555, 270, "Only estate admins can open Events", 21, weight=600, anchor="middle")
    else:
        s.arrow([(80, 210), (80, 290), (900, 290)], "GET /management/v1/events", tone="other", at=None)
        s.cross(door.x, 290, 46)
        s.text(1120, 375, "403 can_observe_events required", 22, weight=600, anchor="end")
    return s


def _planes() -> Scene:
    s = Scene(470)
    s.zone(20, 20, 380, 430, "Python · uv.lock")
    s.box(50, 75, 150, 150, "catalog", icon="door-open", size=20)
    s.box(220, 75, 150, 150, "maintenance", icon="brush-cleaning", size=19)
    s.box(50, 260, 320, 150, "lakehouse", "the library", icon="layers")
    sheet = s.page(500, 130, 200, 210, "catalog-\nopenapi\n.json", tone="lit", size=22)
    s.zone(800, 20, 340, 200, "TypeScript · bun.lock")
    s.zone(800, 250, 340, 200, "Go · go.sum")
    console = s.box(840, 70, 260, 120, "console", icon="globe")
    operator = s.box(840, 300, 260, 120, "operator", icon="refresh-cw")
    s.arrow([(400, 235), sheet.left], "writes", tone="lit", at=(450, 200))
    s.arrow([(700, 190), (750, 190), (750, 130), console.left], tone="lit")
    s.arrow([(700, 280), (750, 280), (750, 360), operator.left], tone="lit")
    return s


def _rename(step: int) -> Scene:
    s = Scene(400)
    files = ("schemas.py", "catalog-openapi.json", "generated/catalog.ts", "warehouses.api.ts")
    tops = ("written by hand", "generated", "generated", "written by hand")
    pages = []
    for i, (name, how) in enumerate(zip(files, tops, strict=True)):
        x = 15 + i * 297
        renamed = step == 2 and i < 3
        s.text(x + 120, 38, name, 21, weight=600, anchor="middle")
        s.text(x + 120, 66, how, 18, color=MUTED, anchor="middle")
        tone = "dark" if step == 2 and i == 3 else "lit" if renamed or i == 3 else "plain"
        pages.append(s.page(x, 90, 240, 170, "admins_unknown" if renamed else "admins_unanswered", tone=tone, size=20, mono=True))
    s.arrow([pages[0].right, pages[1].left], tone="lit" if step == 2 else "plain")
    s.arrow([pages[1].right, pages[2].left], tone="lit" if step == 2 else "plain")
    s.arrow([pages[2].right, pages[3].left], tone="dark" if step == 2 else "plain", head=False)
    if step == 1:
        s.check((pages[2].x + 240 + pages[3].x) / 2, 175, 38)
        s.text(898, 310, "the compiler\ncompares them", 20, anchor="middle", weight=600)
    else:
        s.cross((pages[2].x + 240 + pages[3].x) / 2, 175, 42)
        s.text(1145, 318, "svelte-check: “admins_unanswered is not a field of the model”", 21, weight=600, anchor="end")
    return s


def _imports(step: int) -> Scene:
    s = Scene(470)
    chain = step == 2
    catalog = s.box(90, 15, 420, 110, "catalog", "services.warehouses" if chain else "", icon="door-open")
    maintenance = s.box(650, 15, 420, 110, "maintenance", icon="brush-cleaning", tone="faint" if chain else "plain")
    s.zone(40, 240, 1080, 215, "lakehouse, the library")
    who = s.box(80, 300, 250, 115, "governed", "who may do what", tone="lit" if chain else "plain")
    naming = s.box(455, 300, 250, 115, "naming", "names and ids", tone="plain")
    store = s.box(830, 300, 250, 115, "storage", "the S3 client", tone="lit" if chain else "plain")
    s.arrow([who.right, naming.left])
    if not chain:
        s.arrow([(200, 125), (200, 240)])
        s.arrow([(960, maintenance.y + 110), (960, 240)])
        s.arrow([(490, 300), (490, 125)], tone="dark")
        s.cross(490, 185, 46)
        return s
    s.arrow([(490, 300), (490, 125)], "import", tone="lit", at=(490, 185))
    s.arrow([(510, 70), (580, 70), (580, 185), (955, 185), store.top], tone="lit")
    s.cross(catalog.x + catalog.w - 20, 137, 40)
    return s


def _factory() -> Scene:
    s = Scene(440)
    parts = (
        ("activity", "probes"),
        ("waypoints", "trace"),
        ("scroll-text", "audit"),
        ("file-text", "error\nbodies"),
        ("scale", "body\nlimit"),
        ("clock", "deadline"),
    )
    s.zone(270, 20, 660, 400, "build_service_app", tone="lit")
    for row, (service, image, own, own_icon) in enumerate(
        (("catalog", "door-open", "its doors", "door-open"), ("maintenance", "brush-cleaning", "its loops", "refresh-cw"))
    ):
        y = 150 + row * 190
        s.icon(60, y, image, 46, INK)
        s.text(96, y + 8, service, 22, weight=600)
        for i, (name, label) in enumerate(parts):
            x = 330 + i * 108
            s.icon(x, y - 24, name, 48, MAGENTA)
            s.text(x, y + 32, label, 19, anchor="middle")
        s.icon(1045, y - 24, own_icon, 48, MUTED)
        s.text(1045, y + 32, own, 19, anchor="middle")
    s.line((40, 245), (1130, 245), color="#ddd3d6")
    return s


def _walls() -> Scene:
    s = Scene(450)
    walls = {470: "body limit", 700: "token", 930: "door"}
    for x, name in walls.items():
        s.path(f"M{x},70 H{x + 26} V420 H{x} Z", "plain" if name != "body limit" else "lit")
        s.text(x + 13, 45, name, 22, weight=600, anchor="middle", color=MAGENTA if name == "body limit" else INK)
    for y, name, sub, stop, answer, tone in (
        (130, "300 MB declared", "no token", 470, "413", "lit"),
        (245, "a small body", "no token", 700, "401", "dark"),
        (360, "a small body", "Alice's token", 930, "200", "plain"),
    ):
        sender = s.box(20, y - 42, 240, 84, name, sub, size=20)
        s.arrow([sender.right, (stop, y)], tone=tone)
        if answer == "200":
            s.check(stop + 13, y, 42)
        else:
            s.cross(stop + 13, y, 42)
        s.text(stop + 52, y + 9, answer, 28, weight=600, color=MAGENTA if tone == "lit" else INK)
    return s


def _tests() -> Scene:
    s = Scene(460)
    test = s.person(75, 225, "a test", icon="list-checks", tone="lit", size=92)
    door = s.box(270, 130, 190, 190, "catalog", icon="door-open", tone="full")
    s.arrow([test.right, door.left], "HTTP", tone="lit")
    s.zone(590, 20, 555, 200, "real")
    s.zone(590, 245, 555, 200, "a stand-in", tone="gone")
    for i, (real, image) in enumerate((("Postgres", "database"), ("OpenFGA", "shield-check"), ("Lance", "layers"))):
        s.box(610 + i * 178, 70, 160, 130, real, icon=image, tone="lit", size=20)
    for i, (instead, what) in enumerate((("moto", "for S3"), ("a fake bus", "for NATS"), ("a test issuer", "for sign-in"))):
        s.box(610 + i * 178, 295, 160, 130, instead, what, tone="gone", size=20)
    s.arrow([(460, 180), (590, 180)], tone="lit")
    s.arrow([(460, 280), (590, 280)], dashed=True)
    return s


def _tools() -> Scene:
    s = Scene(450)
    sheet = s.page(60, 60, 330, 325, "", tone="lit")
    s.text(90, 118, "mise.toml", 25, weight=600)
    s.code(90, 152, ['bun     = "1.5.0"', 'dagger  = "1.0.0"', 'helm    = "4.3.3"', 'kubectl = "1.37.4"', 'uv      = "0.14.0"', "…"], size=20)
    for i, (name, sub, image) in enumerate(
        (("your laptop", "make", "user"), ("a Dagger lane", "dagger call", "boxes"), ("a CI job", "GitHub Actions", "server"))
    ):
        box = s.box(830, 20 + i * 145, 290, 115, name, sub, icon=image)
        start = (sheet.x + sheet.w, 162.5 + i * 60)
        s.arrow([start, box.left] if i == 1 else [start, (610, start[1]), (610, box.left[1]), box.left], tone="lit")
    return s


def _journey(step: int) -> Scene:
    s = Scene(430)
    sha = "e6c5532f9"
    lit = {1: 1, 2: 2, 3: 3}[step]

    def tone(index: int) -> str:
        return "gone" if index > lit else "lit" if index == lit else "plain"

    def tag(index: int) -> str:
        return sha if index <= lit else ""

    commit = s.page(20, 90, 200, 170, sha, tone="plain", size=22, mono=True)
    pin = s.page(330, 90, 200, 170, tag(1), tone=tone(1), size=22, mono=True)
    image = s.box(640, 90, 200, 170, tag(2), icon="boxes" if lit >= 2 else "", tone=tone(2), size=22)
    pod = s.box(950, 90, 190, 170, tag(3), icon="server" if lit >= 3 else "", tone=tone(3), size=22)
    for spot, name in ((commit, "the commit"), (pin, "values-live-pins.yaml"), (image, "the image"), (pod, "the pod")):
        s.text(spot.centre[0], 62, name, 20, weight=600, anchor="middle", color=MUTED)
    s.arrow([commit.right, pin.left], tone="lit" if step == 1 else "plain")
    if step >= 2:
        s.arrow([pin.right, image.left], tone="lit" if step == 2 else "plain")
    if step == 2:
        s.arrow([commit.bottom, (120, 330), (740, 330), image.bottom], "built from this commit", tone="lit")
    if step == 3:
        s.arrow([image.right, pod.left], tone="lit")
        s.arrow([pod.bottom, (1045, 350), (120, 350), commit.bottom], "git show e6c5532f9", tone="other")
    return s


def _limits() -> Scene:
    s = Scene(400)
    limits = (
        ("refresh-cw", "A reload goes\nback to the issuer"),
        ("type", "Injected CSS\ngets through"),
        ("git-commit-horizontal", "CI judges what is\nalready on main"),
        ("archive", "The test store\nenforces no policy"),
    )
    for i, (name, words) in enumerate(limits):
        x = 145 + i * 290
        s.icon(x, 110, name, 96, MAGENTA)
        s.text(x, 220, words, 24, weight=600, anchor="middle")
    return s


def draw(out: Path) -> None:
    """Write every drawing of the deck."""
    singles = {"clients": _clients, "no-server": _no_server, "policy": _policy, "renew": _renew, "planes": _planes, "factory": _factory}
    singles |= {"walls": _walls, "tests": _tests, "tools": _tools, "limits": _limits}
    for name, scene in singles.items():
        scene().save(out / f"13-{name}.svg")
    for name, frames, frame in (("stolen", 4, _stolen), ("memory", 2, _memory), ("guard", 2, _guard)):
        film(out, f"13-{name}", frames, frame)
    for name, frames, frame in (("rename", 2, _rename), ("imports", 2, _imports), ("journey", 3, _journey)):
        film(out, f"13-{name}", frames, frame)
    calls(
        [("issuer", "key-round"), ("browser", "globe"), ("catalog", "door-open")],
        [
            (1, 0, "sign in, with the code_challenge", "plain"),
            (0, 1, "a code", "plain"),
            (1, 0, "the code and the code_verifier", "lit"),
            (0, 1, "tokens", "plain"),
            (1, 2, "a request, with the access token", "plain"),
            (2, 1, "200", "plain"),
        ],
    ).save(out / "13-sign-in.svg")
    counted = (("services/catalog", 2078), ("tests/integration", 1588), ("packages/lakehouse", 701), ("tests/e2e-py", 537))
    counted += (("tests/chart", 363), ("services/maintenance", 299), ("tests/unit", 103))
    bars([(name, number, f"{number:,}") for name, number in counted], lit=(6,), row_h=66).save(out / "13-counts.svg")
