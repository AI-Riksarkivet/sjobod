"""The diagrams of deck 13, `13-the-console-and-the-code.md`."""

from pathlib import Path

from svgkit import GAP, HAIR, INK, MAGENTA, MUTED, Diagram, Message, Span, bars, sequence, timeline


def _box(d: Diagram, x: float, y: float, w: float, title: str, sub: str, *, strong: bool = False, outside: bool = False) -> None:
    """A part without an icon, 84 high, so that a full module name fits."""
    border, fill = (MAGENTA, MAGENTA) if strong else (HAIR if outside else MAGENTA, "#ffffff")
    d.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="84" rx="12" fill="{fill}" stroke="{border}" stroke-width="2.5"/>')
    d.fits(title, 22, 600, w - 20)
    d.fits(sub, 18, 400, w - 20)
    d.text(x + w / 2, y + 36, title, 22, weight=600, color="#ffffff" if strong else INK, middle=True)
    d.text(x + w / 2, y + 65, sub, 18, color="#ffffff" if strong else MUTED, middle=True)


def _planes(path: Path) -> None:
    d = Diagram(1600, 540)
    d.group(20, 0, 760, 330, "Python · uv.lock", "layers")
    _box(d, 50, 60, 335, "services/catalog", "67,977 lines, FastAPI", strong=True)
    _box(d, 415, 60, 335, "services/maintenance", "10,320 lines, a worker")
    _box(d, 230, 218, 340, "packages/lakehouse", "20,406 lines, no program")
    d.arrow([(320, 144), (320, 218 - GAP)], "imports", at=(320, 184))
    d.arrow([(490, 144), (490, 218 - GAP)], "imports", at=(490, 184))
    d.group(860, 0, 340, 330, "TypeScript · bun.lock", "layout-dashboard")
    _box(d, 885, 60, 290, "frontend/console", "36,284 lines, Svelte 5")
    _box(d, 885, 218, 290, "@ui-kit/core", "a commit of another repo", outside=True)
    d.arrow([(1030, 144), (1030, 218 - GAP)], "compiles", at=(1030, 184))
    d.group(1240, 0, 340, 330, "Go · go.sum", "refresh-cw")
    _box(d, 1265, 60, 290, "operator/", "4,706 lines")
    _box(d, 1265, 218, 290, "controller-runtime", "a library", outside=True)
    d.arrow([(1410, 144), (1410, 218 - GAP)], "imports", at=(1410, 184))
    _box(d, 480, 430, 640, "docs/catalog-openapi.json", "190 paths, written by scripts/gen_openapi.py from the app itself", strong=True)
    d.arrow([(35, 102), (35, 472), (480 - GAP, 472)], "generates", at=(250, 472))
    d.arrow([(50, 102), (35, 102)], head=False)
    d.arrow([(1120, 455), (1220, 455), (1220, 102), (1175 + GAP, 102)], dashed=True)
    d.pill((1150, 382), "catalog.ts, 25,858 lines")
    d.arrow([(1120, 490), (1590, 490), (1590, 102), (1555 + GAP, 102)], "doors.gen.go, 12,788 lines", at=(1380, 490), dashed=True)
    d.save(path)


def _sign_in(path: Path) -> None:
    actors = [("Browser", "user", True), ("Console's server", "layout-dashboard", False), ("Issuer", "fingerprint", True), ("Catalog", "door-open", False)]
    rows = [
        "The page loads, and nobody is signed in",
        Message("Browser", "Console's server", "GET /projects, then /config.json", "92 and 349 ms"),
        Message("Browser", "Issuer", "GET /.well-known/openid-configuration", "385 ms"),
        Message("Browser", "Issuer", "GET /auth?…&code_challenge=F94Swgln5kaa…&state=fb7255de…", "395 ms", strong=True),
        "The issuer sends the browser back, and the page loads again",
        Message("Browser", "Console's server", "GET /auth/callback?code=…&state=…", "401 ms"),
        Message("Browser", "Issuer", "POST /token, code and code_verifier", "540 ms", strong=True),
        Message("Issuer", "Browser", "access token, refresh token", reply=True),
        "Every request from now on",
        Message("Browser", "Catalog", "GET /api/catalog/management/v1/me, Bearer …", "574 ms"),
        Message("Browser", "Catalog", "GET …/management/v1/projects, Bearer …", "691 ms"),
    ]
    sequence(path, actors, rows, row_height=46)


def _session(path: Path) -> None:
    d = Diagram(1600, 330)
    d.state(20, 30, 290, "signed out", "no session")
    d.state(480, 30, 290, "at the issuer", "one key in sessionStorage")
    d.state(960, 30, 290, "signed in", "tokens in memory", strong=True)
    d.state(960, 226, 290, "renewing", "one exchange, shared")
    d.state(480, 226, 290, "ended", "the page stays", bad=True)
    d.arrow([(310, 67), (480 - GAP, 67)], "login()")
    d.arrow([(770, 67), (960 - GAP, 67)], "code and verifier")
    d.arrow([(1040, 104), (1040, 226 - GAP)])
    d.pill((960, 164), "401, or nearly expired")
    d.arrow([(1170, 226), (1170, 104 + GAP)], "new token", at=(1190, 164))
    d.arrow([(960, 263), (770 + GAP, 263)], "refused")
    d.arrow([(625, 226), (625, 104 + GAP)], "sign in again", at=(625, 164))
    d.arrow([(1250, 67), (1500, 67), (1500, 8), (165, 8), (165, 30 - GAP)], "a reload, or sign out: the memory is gone", at=(860, 8))
    d.save(path)


def _late_answer(path: Path) -> None:
    lanes = [
        ("The first read", [Span(0, 9, "generation 1: its answer is slow, and dropped", bad=True)]),
        ("The write", [Span(2, 4, "create project")]),
        ("Its refreshIfRead()", [Span(4, 7, "generation 2: shown", strong=True)]),
    ]
    timeline(path, lanes, [(0, "page opens"), (4, "write answered"), (7, "newer answer"), (9, "older answer")], lane_height=64)


def _tests(path: Path) -> None:
    rows = [
        ("services/catalog", 1970.0, "1,970"),
        ("tests/integration", 1503.0, "1,503"),
        ("packages/lakehouse", 704.0, "704"),
        ("tests/e2e-py", 529.0, "529, on a cluster"),
        ("tests/chart", 349.0, "349"),
        ("services/maintenance", 299.0, "299"),
        ("tests/unit", 125.0, "125"),
        ("console, in a browser", 316.0, "316"),
        ("operator, Go", 40.0, "40"),
    ]
    bars(path, rows, width=1000, strong=1, name_w=270)


def _journey(path: Path) -> None:
    actors = [("You", "user", True), ("git", "git-branch", False), ("Dagger", "boxes", False), ("Registry", "archive", True), ("Cluster", "server", True)]
    rows = [
        "26 December, 14:41",
        Message("You", "git", "commit f6d5cc0", "14:41:23"),
        Message("You", "git", "set two tags in a file"),
        Message("You", "Dagger", "make k3s-build: that commit's tree"),
        Message("Dagger", "Registry", "lance-rest-catalog:f6d5cc0e7", strong=True),
        "Release 317",
        Message("You", "Cluster", "make k3s-up: helm upgrade --wait", strong=True),
        Message("Cluster", "Registry", "pull the images"),
        Message("You", "Cluster", "meanwhile 1,208 reads, all 200"),
        Message("You", "git", "commit the pins", "14:44:41"),
    ]
    sequence(path, actors, rows, row_height=46)


def draw(out: Path) -> None:
    """Write the deck's diagrams to `out`."""
    _planes(out / "13-planes.svg")
    _sign_in(out / "13-sign-in.svg")
    _session(out / "13-session.svg")
    _late_answer(out / "13-late-answer.svg")
    _tests(out / "13-tests.svg")
    _journey(out / "13-journey.svg")
