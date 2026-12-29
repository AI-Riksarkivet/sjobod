"""The drawing kit of the decks: things drawn as what they are, in grey, with one thing lit.

A `Scene` is measured in the pixels of the slide, 1160 wide, so a size here is the size a room sees. `Scene.save` writes the drawing
and puts into `FAULTS` what a room could not read in it: text that is too small, that runs out of its shape or the canvas, that touches
other text or is crossed by a line, and shapes that half cover each other. `build.py` refuses a deck that has any.

A shape takes a tone:

    plain   what the picture is about
    faint   context, or what an earlier frame showed
    lit     where to look: one thing in a picture
    full    the same, stronger: the thing that acts
    other   the second of two actors, never decoration
    dark    a refusal or a failure, which also carries a cross
    gone    not there: not yet, or no longer
"""

import base64
import itertools
import json
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Final, cast


HERE: Final = Path(__file__).parent
FONTS: Final = HERE.parent / "theme" / "fonts"
WIDTHS: Final[dict[str, dict[str, float]]] = cast("dict[str, dict[str, float]]", json.loads((HERE / "opensans-widths.json").read_text()))
#: The advance of every character of DejaVu Sans Mono, in ems.
MONO: Final = 0.602

INK, MUTED, FAINT, WHITE = "#1f1a1c", "#6d6265", "#9b8f93", "#ffffff"
LINE, HAIR, PANEL = "#a3979b", "#ddd3d6", "#f7f3f4"
MAGENTA, TINT = "#b44b6f", "#f8e9ef"
BLUE, BLUE_TINT = "#1d6fb8", "#e5eff8"

#: Each tone's border, fill, text and quieter text.
TONES: Final[dict[str, tuple[str, str, str, str]]] = {
    "plain": (LINE, WHITE, INK, MUTED),
    "faint": (HAIR, WHITE, FAINT, FAINT),
    "lit": (MAGENTA, TINT, INK, MUTED),
    "full": (MAGENTA, MAGENTA, WHITE, WHITE),
    "other": (BLUE, BLUE_TINT, INK, MUTED),
    "dark": (INK, INK, WHITE, WHITE),
    "gone": (LINE, "none", FAINT, FAINT),
}

NAME, SUB, SMALLEST = 23, 19, 18
#: A row of files counts one for each, so this is well above the nine or so different things a picture should hold.
MOST_SHAPES: Final = 20
MOST_CALLS: Final = 7
#: Air between an arrowhead and what it points at.
GAP: Final = 7
#: What is wrong with the drawings saved so far.
FAULTS: Final[list[str]] = []

type Point = tuple[float, float]


def text_width(text: str, size: float, weight: int = 400, *, mono: bool = False) -> float:
    """The width of `text` in pixels; a character the table lacks counts as a wide one."""
    if mono:
        return len(text) * MONO * size
    table = WIDTHS[str(weight)]
    return sum(table.get(char, 0.6) for char in text) * size


def icon(name: str, color: str) -> str:
    """The SVG of the icon `name`, drawn in `color`."""
    drawn = (HERE / "icons" / f"{name}.svg").read_text()
    return drawn.replace('stroke="currentColor"', f'stroke="{color}"').replace('stroke-width="2"', 'stroke-width="1.6"')


def esc(text: str) -> str:
    """`text` as it is written inside an SVG element."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Spot:
    """Where a shape lies, and the points an arrow joins it at."""

    def __init__(self, x: float, y: float, w: float, h: float) -> None:
        self.x, self.y, self.w, self.h = x, y, w, h
        self.left, self.right = (x, y + h / 2), (x + w, y + h / 2)
        self.top, self.bottom = (x + w / 2, y), (x + w / 2, y + h)
        self.centre = (x + w / 2, y + h / 2)

    def holds(self, other: Spot) -> bool:
        """Whether `other` lies wholly inside this one."""
        return self.x <= other.x and self.y <= other.y and self.x + self.w >= other.x + other.w and self.y + self.h >= other.y + other.h

    def meets(self, other: Spot, slack: float = 1) -> bool:
        """Whether the two overlap by more than `slack`."""
        across = min(self.x + self.w, other.x + other.w) - max(self.x, other.x)
        down = min(self.y + self.h, other.y + other.h) - max(self.y, other.y)
        return across > slack and down > slack

    def crossed(self, a: Point, b: Point) -> bool:
        """Whether the line from `a` to `b` runs through it."""
        points = [(a[0] + (b[0] - a[0]) * i / 200, a[1] + (b[1] - a[1]) * i / 200) for i in range(201)]
        return any(self.x + 2 < x < self.x + self.w - 2 and self.y + 3 < y < self.y + self.h - 3 for x, y in points)


class Scene:
    """One drawing. What is drawn later lies in front, and arrows lie behind everything."""

    def __init__(self, height: float = 480, width: float = 1160) -> None:
        self.width, self.height = width, height
        self.back: list[str] = []
        self.lines: list[str] = []
        self.front: list[str] = []
        self.errors: list[str] = []
        self.words: list[tuple[Spot, str, bool]] = []
        self.shapes: list[tuple[Spot, str]] = []
        self.marks: list[tuple[Spot, str]] = []
        self.segments: list[tuple[Point, Point]] = []
        self.mono = False

    # ------------------------------------------------------------------ text

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: float = SUB,
        *,
        weight: int = 400,
        color: str = INK,
        anchor: str = "start",
        mono: bool = False,
        backed: bool = False,
        room: float | None = None,
    ) -> Spot:
        """One or more lines of text, the first with its baseline at `y`. `anchor` is start, middle or end.

        `backed` says that a filled shape lies behind it, so a line may too. `room` is the width it must fit in.
        """
        self.mono = self.mono or mono
        lines, step = text.split("\n"), size * 1.32
        wide = max(text_width(line, size, weight, mono=mono) for line in lines)
        left = x - {"start": 0.0, "middle": wide / 2, "end": wide}[anchor]
        spot = Spot(left, y - size * 0.78, wide, size * 0.98 + step * (len(lines) - 1))
        self.words.append((spot, text.replace("\n", " "), backed))
        if size < SMALLEST:
            self.errors.append(f"{text!r} is {size} px, and a room reads {SMALLEST}")
        if room is not None and wide > room:
            self.errors.append(f"{text!r} needs {wide:.1f} px and has {room:.1f}")
        look = f'font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}"'
        look += ' font-family="DejaVu Sans Mono, monospace" xml:space="preserve"' if mono else ""
        self.front.extend(f'<text x="{x}" y="{y + step * i}" {look}>{esc(line)}</text>' for i, line in enumerate(lines))
        return spot

    def _inside(self, spot: Spot, name: str, sub: str, tone: str, size: float, *, mono: bool = False) -> None:
        """`name` over `sub`, both centred in `spot`."""
        ink, quiet = TONES[tone][2:]
        rows = [(line, size, 600, ink, mono) for line in name.split("\n") if line] + [(line, SUB, 400, quiet, False) for line in sub.split("\n") if line]
        tall = sum(row[1] * 1.32 for row in rows)
        if tall > spot.h:
            self.errors.append(f"{name!r} needs {tall:.0f} px of height and has {spot.h:.0f}")
        y = spot.centre[1] - tall / 2
        for line, height, weight, color, code in rows:
            self.text(spot.centre[0], y + height * 1.02, line, height, weight=weight, color=color, anchor="middle", mono=code, room=spot.w - 12)
            y += height * 1.32

    # ---------------------------------------------------------------- shapes

    def _solid(self, spot: Spot, what: str) -> Spot:
        self.shapes.append((spot, what))
        return spot

    def _mark(self, x: float, y: float, size: float, what: str) -> Spot:
        spot = Spot(x - size / 2, y - size / 2, size, size)
        self.marks.append((spot, what))
        return spot

    def path(self, d: str, tone: str = "plain", *, fill: str | None = None, width: float = 2, layer: str = "front") -> None:
        """A shape of the caller's own, `d` as SVG writes a path."""
        border, inside = TONES[tone][:2]
        dash = ' stroke-dasharray="7 6"' if tone == "gone" else ""
        drawn = f'<path d="{d}" fill="{fill or inside}" stroke="{border}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"{dash}/>'
        (self.back if layer == "back" else self.front).append(drawn)

    def icon(self, x: float, y: float, name: str, size: float = 40, color: str = MUTED) -> Spot:
        """An icon on its own, centred on the point."""
        data = base64.b64encode(icon(name, color).encode()).decode()
        self.front.append(f'<image href="data:image/svg+xml;base64,{data}" x="{x - size / 2}" y="{y - size / 2}" width="{size}" height="{size}"/>')
        return self._mark(x, y, size, f"the icon {name}")

    def zone(self, x: float, y: float, w: float, h: float, label: str = "", *, tone: str = "") -> Spot:
        """A pale area behind things that belong together, with its name at the top left. With a tone it has that tone's border."""
        edge = f' stroke="{TONES[tone][0]}" stroke-width="2"' if tone else ""
        dash = ' stroke-dasharray="7 6"' if tone == "gone" else ""
        fill = WHITE if tone == "gone" else PANEL
        self.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}"{edge}{dash}/>')
        if label:
            self.text(x + 18, y + 30, label, SUB, weight=600, color=MUTED, room=w - 30)
        spot = Spot(x, y, w, h)
        self.marks.append((spot, f"the area {label!r}"))
        return spot

    def box(self, x: float, y: float, w: float, h: float, name: str, sub: str = "", *, tone: str = "plain", icon: str = "", size: float = NAME) -> Spot:
        """A part of the system: a service, a program. The icon stands above the name, or left of it in a box less than 120 high."""
        border, fill = TONES[tone][:2]
        dash = ' stroke-dasharray="7 6"' if tone == "gone" else ""
        spot = self._solid(Spot(x, y, w, h), name or icon)
        self.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{border}" stroke-width="2"{dash}/>')
        color = {"full": WHITE, "dark": WHITE, "lit": MAGENTA, "other": BLUE, "faint": FAINT, "gone": FAINT}.get(tone, MUTED)
        if not icon:
            self._inside(spot, name, sub, tone, size)
        elif h < 120:
            self.icon(x + 36, y + h / 2, icon, 34, color)
            self._inside(Spot(x + 56, y, w - 64, h), name, sub, tone, size)
        else:
            tall = size * 1.32 * (name.count("\n") + 1) + SUB * 1.32 * (sub.count("\n") + 1 if sub else 0)
            top = y + (h - 52 - tall) / 2
            self.icon(x + w / 2, top + 22, icon, 44, color)
            self._inside(Spot(x, top + 52, w, tall if top > y else 0), name, sub, tone, size)
        return spot

    def page(
        self, x: float, y: float, w: float, h: float, name: str = "", sub: str = "", *, tone: str = "plain", size: float = NAME, mono: bool = False
    ) -> Spot:
        """A file: a sheet with a folded corner, with its name on it."""
        fold = min(w * 0.24, h * 0.24, 34)
        self.path(f"M{x},{y} H{x + w - fold} L{x + w},{y + fold} V{y + h} H{x} Z", tone)
        self.path(f"M{x + w - fold},{y} V{y + fold} H{x + w}", tone, fill="none")
        spot = self._solid(Spot(x, y, w, h), name or "a page")
        if name or sub:
            self._inside(spot, name, sub, tone, size, mono=mono)
        return spot

    def disk(self, x: float, y: float, w: float, h: float, name: str = "", sub: str = "", *, tone: str = "plain") -> Spot:
        """A database."""
        lid = min(w * 0.14, 22)
        self.path(f"M{x},{y + lid} V{y + h - lid} A{w / 2},{lid} 0 0 0 {x + w},{y + h - lid} V{y + lid}", tone)
        self.path(f"M{x},{y + lid} A{w / 2},{lid} 0 0 1 {x + w},{y + lid} A{w / 2},{lid} 0 0 1 {x},{y + lid} Z", tone)
        self._inside(Spot(x, y + lid, w, h - lid), name, sub, tone, NAME)
        return self._solid(Spot(x, y, w, h), name)

    def bucket(self, x: float, y: float, w: float, h: float, label: str = "", *, tone: str = "plain") -> Spot:
        """The object store, open at the top so that files can stand in it. Its name lies along the bottom."""
        lean = min(w * 0.06, 26)
        border = TONES[tone][0]
        self.back.append(
            f'<path d="M{x},{y} L{x + lean},{y + h - 12} Q{x + lean + 2},{y + h} {x + lean + 16},{y + h} H{x + w - lean - 16} '
            f'Q{x + w - lean - 2},{y + h} {x + w - lean},{y + h - 12} L{x + w},{y}" fill="{PANEL}" stroke="{border}" stroke-width="3" stroke-linecap="round"/>'
        )
        if label:
            self.text(x + w / 2, y + h - 16, label, SUB, weight=600, color=MUTED, anchor="middle", room=w - 2 * lean)
        return Spot(x, y, w, h)

    def envelope(self, x: float, y: float, w: float = 74, *, tone: str = "lit") -> Spot:
        """An event."""
        h = w * 0.66
        self.path(f"M{x},{y} H{x + w} V{y + h} H{x} Z", tone)
        flap = WHITE if tone in {"full", "dark"} else TONES[tone][0]
        dash = ' stroke-dasharray="7 6"' if tone == "gone" else ""
        self.front.append(
            f'<path d="M{x},{y} L{x + w / 2},{y + h * 0.56} L{x + w},{y}" fill="none" stroke="{flap}" stroke-width="2" stroke-linejoin="round"{dash}/>'
        )
        return self._solid(Spot(x, y, w, h), "an envelope")

    def person(self, x: float, y: float, name: str, *, tone: str = "plain", icon: str = "user", size: float = 64) -> Spot:
        """Somebody, or somebody's program: a round portrait centred on the point, the name under it. Its `bottom` lies under the name."""
        border, fill, ink, _ = TONES[tone]
        color = WHITE if tone in {"full", "dark"} else {"lit": MAGENTA, "other": BLUE, "faint": FAINT, "gone": FAINT}.get(tone, MUTED)
        self.front.append(f'<circle cx="{x}" cy="{y}" r="{size / 2}" fill="{fill}" stroke="{border}" stroke-width="2"/>')
        self.icon(x, y, icon, size * 0.56, color)
        if name:
            self.text(x, y + size / 2 + 26, name, 20, weight=600, color=INK if ink == WHITE else ink, anchor="middle")
        spot = self._solid(Spot(x - size / 2, y - size / 2, size, size), name or icon)
        if name:
            spot.bottom = (x, y + size / 2 + 38)
        return spot

    def pill(self, x: float, y: float, name: str, *, tone: str = "plain", w: float = 0, size: float = 20) -> Spot:
        """A state, or a short value on its own, centred on the point."""
        border, fill, ink, _ = TONES[tone]
        wide, h = max(w, text_width(name, size, 600) + 44), size + 26
        dash = ' stroke-dasharray="7 6"' if tone == "gone" else ""
        self.front.append(
            f'<rect x="{x - wide / 2}" y="{y - h / 2}" width="{wide}" height="{h}" rx="{h / 2}" fill="{fill}" stroke="{border}" stroke-width="2"{dash}/>'
        )
        self.text(x, y + size * 0.36, name, size, weight=600, color=ink, anchor="middle")
        return self._solid(Spot(x - wide / 2, y - h / 2, wide, h), name)

    def table(
        self,
        x: float,
        y: float,
        widths: Sequence[float],
        rows: Sequence[Sequence[str]],
        *,
        tones: Mapping[int | tuple[int, int], str] | None = None,
        row_h: float = 42,
    ) -> Spot:
        """Rows as they are stored. Row 0 is the head. `tones` gives a row, or one cell as (row, column), a tone; a `gone` one is struck out."""
        toned = tones or {}
        for (r, row), (c, w) in itertools.product(enumerate(rows), enumerate(widths)):
            tone = toned.get((r, c), toned.get(r, "plain"))
            border, fill, ink, _ = TONES[tone]
            left, top = x + sum(widths[:c]), y + r * row_h
            shade, edge = PANEL if r == 0 and tone == "plain" else fill, HAIR if tone in {"plain", "gone"} else border
            layer = self.back if tone in {"plain", "faint"} else self.front
            layer.append(f'<rect x="{left}" y="{top}" width="{w}" height="{row_h}" fill="{shade}" stroke="{edge}" stroke-width="1.5"/>')
            if row[c]:
                self.text(
                    left + 12,
                    top + row_h / 2 + 6.5,
                    row[c],
                    SUB,
                    weight=600 if r == 0 else 400,
                    color=MUTED if r == 0 and tone == "plain" else ink,
                    room=w - 16,
                )
            if tone == "gone" and row[c]:
                self.front.append(f'<path d="M{left + 10},{top + row_h / 2} H{left + 14 + text_width(row[c], SUB)}" stroke="{INK}" stroke-width="2"/>')
        return Spot(x, y, sum(widths), row_h * len(rows))

    def code(self, x: float, y: float, lines: Sequence[str], *, lit: Sequence[int] = (), size: float = SUB) -> Spot:
        """A few lines of code or output. Those named in `lit` are dark and the rest grey."""
        for index, line in enumerate(lines):
            if line:
                self.text(x, y + size + index * size * 1.55, line, size, mono=True, color=INK if index in lit or not lit else FAINT, weight=400)
        return Spot(x, y, max(text_width(line, size, mono=True) for line in lines), len(lines) * size * 1.55)

    # ----------------------------------------------------------------- lines

    def arrow(
        self,
        points: Sequence[Point],
        label: str = "",
        *,
        tone: str = "plain",
        at: Point | None = None,
        dashed: bool = False,
        head: bool = True,
        mono: bool = False,
    ) -> None:
        """A line through `points`: two may lie anywhere, more bend at right angles.

        `label` stands over the longest stretch when that is level. Else, and with `at`, it stands on the line, which is hidden behind it.
        """
        color = {"plain": LINE, "gone": LINE}.get(tone, TONES[tone][0])
        path = [points[0], *points[1:]]
        for (ax, ay), (bx, by) in itertools.pairwise(path) if len(path) > 2 else ():
            if abs(ax - bx) > 0.5 and abs(ay - by) > 0.5:
                self.errors.append(f"a bent arrow runs diagonally, {(ax, ay)} to {(bx, by)}")
        for (ax, ay), (bx, by) in itertools.pairwise(path):
            if 0.5 < abs(ay - by) < 12 < abs(ax - bx) or 0.5 < abs(ax - bx) < 12 < abs(ay - by):
                off = min(abs(ax - bx), abs(ay - by))
                self.errors.append(f"an arrow is {off:g} px from level or upright, and should be: {(ax, ay)} to {(bx, by)}")
        if head:
            path[-1] = _short_of(path[-2], path[-1])
        self.segments.extend(itertools.pairwise(path))
        dash = ' stroke-dasharray="8 7"' if dashed or tone == "gone" else ""
        marker = f' marker-end="url(#head{color[1:]})"' if head else ""
        self.lines.append(f'<path d="{_rounded(path)}" fill="none" stroke="{color}" stroke-width="2.75" stroke-linecap="round"{dash}{marker}/>')
        if label:
            a, b = max(itertools.pairwise(path), key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
            self._label(a, b, label, tone, at, mono=mono)

    def _label(self, a: Point, b: Point, label: str, tone: str, at: Point | None, *, mono: bool) -> None:
        """What an arrow carries: over a level stretch, else on the line with the line hidden behind it."""
        x, y = at or ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        ink = {"lit": MAGENTA, "full": MAGENTA, "other": BLUE, "dark": INK}.get(tone, MUTED)
        more, step = label.count("\n"), SUB * 1.32
        if at is None and a[1] == b[1]:
            self.text(x, y - 13 - step * more, label, SUB, weight=600, color=ink, anchor="middle", mono=mono)
            return
        wide = max(text_width(line, SUB, 600, mono=mono) for line in label.split("\n")) + 14
        tall = step * (more + 1) + 6
        self.front.append(f'<rect x="{x - wide / 2}" y="{y - tall / 2}" width="{wide}" height="{tall}" fill="{WHITE}"/>')
        self.text(x, y + 6 - step * more / 2, label, SUB, weight=600, color=ink, anchor="middle", mono=mono, backed=True)

    def line(self, a: Point, b: Point, *, color: str = LINE, width: float = 2, dashed: bool = False) -> None:
        """A plain line, such as a border or a guide."""
        self.segments.append((a, b))
        dash = ' stroke-dasharray="6 6"' if dashed else ""
        self.lines.append(f'<path d="M{a[0]},{a[1]} L{b[0]},{b[1]}" stroke="{color}" stroke-width="{width}" stroke-linecap="round"{dash}/>')

    def brace(self, x1: float, x2: float, y: float, label: str, *, color: str = MUTED, below: bool = True) -> None:
        """A bracket along things that share `label`."""
        turn = 10 if below else -10
        self.lines.append(f'<path d="M{x1},{y} v{turn} H{x2} v{-turn}" fill="none" stroke="{color}" stroke-width="2"/>')
        self.text((x1 + x2) / 2, y + (36 if below else -20), label, SUB, weight=600, color=color, anchor="middle")

    def axis(self, y: float, moments: Mapping[int, str], *, lit: int | None = None, start: float = 40, end: float = 1120) -> None:
        """Time, from left to right, with a dot and a name at each moment's `x`. The one at `lit` is the moment that decides."""
        self.line((start, y), (end, y), width=3)
        for x, name in moments.items():
            self.front.append(f'<circle cx="{x}" cy="{y}" r="{15 if x == lit else 9}" fill="{MAGENTA if x == lit else MUTED}"/>')
            self.text(x, y + 50, name, NAME, weight=600, color=MAGENTA if x == lit else INK, anchor="middle")

    # ----------------------------------------------------------------- marks

    def cross(self, x: float, y: float, size: float = 30) -> None:
        """No: refused, lost or broken."""
        self._mark(x, y, size, "a cross")
        r = size * 0.2
        self.front.append(
            f'<circle cx="{x}" cy="{y}" r="{size / 2}" fill="{INK}" stroke="{WHITE}" stroke-width="2.5"/>'
            f'<path d="M{x - r},{y - r} L{x + r},{y + r} M{x + r},{y - r} L{x - r},{y + r}" stroke="{WHITE}" stroke-width="3.2" stroke-linecap="round"/>'
        )

    def check(self, x: float, y: float, size: float = 30, *, color: str = MAGENTA) -> None:
        """Yes: passed or landed."""
        self._mark(x, y, size, "a check")
        r = size / 30
        self.front.append(
            f'<circle cx="{x}" cy="{y}" r="{size / 2}" fill="{color}" stroke="{WHITE}" stroke-width="2.5"/>'
            f'<path d="M{x - 6.5 * r},{y + 0.5 * r} L{x - 1.8 * r},{y + 5.2 * r} L{x + 6.8 * r},{y - 4.8 * r}" fill="none" stroke="{WHITE}" '
            f'stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    def number(self, x: float, y: float, n: int, *, color: str = MAGENTA) -> None:
        """A step's number."""
        self.front.append(f'<circle cx="{x}" cy="{y}" r="16" fill="{color}" stroke="{WHITE}" stroke-width="2.5"/>')
        self.text(x, y + 6.5, str(n), SUB, weight=600, color=WHITE, anchor="middle")

    # ------------------------------------------------------------------ file

    def problems(self) -> list[str]:
        """What a room could not read."""
        found = list(self.errors)
        if len(self.shapes) > MOST_SHAPES:
            found.append(f"{len(self.shapes)} shapes, and {MOST_SHAPES} is the most: split it, or show it in frames")
        canvas = Spot(0, 0, self.width, self.height)
        found += [f"{text!r} runs out of the picture" for spot, text, _ in self.words if not canvas.holds(spot)]
        found += [f"{what} runs out of the picture" for spot, what in [*self.shapes, *self.marks] if not canvas.holds(spot)]
        for (a, one, _), (b, two, _) in itertools.combinations(self.words, 2):
            if a.meets(b, 2):
                found.append(f"{one!r} lies on {two!r}")
        for (spot, text, backed), (start, end) in itertools.product(self.words, self.segments):
            if not backed and spot.crossed(start, end):
                found.append(f"a line runs through {text!r}")
        for (a, one), (b, two) in itertools.combinations(self.shapes, 2):
            if a.meets(b, 3) and not a.holds(b) and not b.holds(a):
                found.append(f"{one!r} half covers {two!r}")
        return found

    def save(self, path: Path) -> None:
        """Write the drawing, and add what a room could not read in it to `FAULTS`."""
        FAULTS.extend(f"{path.name}: {problem}" for problem in self.problems())
        faces = [("Open Sans", 400, "OpenSans-Regular"), ("Open Sans", 600, "OpenSans-SemiBold")] + [("DejaVu Sans Mono", 400, "DejaVuSansMono")] * self.mono
        style = "".join(
            f'@font-face{{font-family:"{family}";font-weight:{weight};src:url("data:font/woff2;base64,'
            f'{base64.b64encode((FONTS / f"{file}.woff2").read_bytes()).decode()}") format("woff2");}}'
            for family, weight, file in faces
        )
        heads = "".join(
            f'<marker id="head{color[1:]}" viewBox="0 0 14 14" refX="11" refY="7" markerWidth="15" markerHeight="15" orient="auto" '
            'markerUnits="userSpaceOnUse">'
            f'<path d="M3,2 L11,7 L3,12" fill="none" stroke="{color}" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round"/></marker>'
            for color in (LINE, HAIR, MAGENTA, BLUE, INK)
        )
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" width="{self.width}" height="{self.height}" '
            f'font-family="Open Sans, sans-serif"><style>{style}</style><defs>{heads}</defs>{"".join([*self.back, *self.lines, *self.front])}</svg>'
        )


def _short_of(a: Point, b: Point) -> Point:
    """`b`, moved `GAP` towards `a`."""
    length = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 or 1
    return b[0] - (b[0] - a[0]) / length * GAP, b[1] - (b[1] - a[1]) / length * GAP


def _rounded(points: Sequence[Point], radius: float = 14) -> str:
    """A path through `points` whose bends are rounded."""
    path = f"M{points[0][0]},{points[0][1]}"
    for (ax, ay), (bx, by), (cx, cy) in zip(points, points[1:], points[2:], strict=False):
        ux, uy = (bx > ax) - (bx < ax), (by > ay) - (by < ay)
        vx, vy = (cx > bx) - (cx < bx), (cy > by) - (cy < by)
        path += f" L{bx - ux * radius},{by - uy * radius} Q{bx},{by} {bx + vx * radius},{by + vy * radius}"
    return path + f" L{points[-1][0]},{points[-1][1]}"


def film(out: Path, name: str, frames: int, draw: Callable[[int], Scene]) -> None:
    """The same picture `frames` times, each a step further: `draw(1)` is written as `<name>-1.svg`, and so on."""
    for step in range(1, frames + 1):
        draw(step).save(out / f"{name}-{step}.svg")


def bars(rows: Sequence[tuple[str, float, str]], *, lit: Collection[int] = (), name_w: float = 330, row_h: float = 90) -> Scene:
    """How much of each: a name, a length and the value written at its end. Those in `lit` are where to look."""
    scene = Scene(row_h * len(rows) + 10)
    room = scene.width - name_w - 30 - max(text_width(value, NAME, 600) for _, _, value in rows) - 14
    top = max(amount for _, amount, _ in rows)
    for index, (name, amount, value) in enumerate(rows):
        y, long = 8 + index * row_h, max(3, amount / top * room)
        ink = INK if index in lit or not lit else MUTED
        scene.text(name_w, y + row_h / 2, name, 21, anchor="end", color=ink, room=name_w)
        fill = MAGENTA if index in lit else LINE
        scene.back.append(f'<rect x="{name_w + 22}" y="{y + 10}" width="{long}" height="{row_h - 40}" rx="4" fill="{fill}"/>')
        scene.text(name_w + 22 + long + 14, y + row_h / 2 + 2, value, NAME, weight=600, color=ink)
    return scene


def calls(actors: Sequence[tuple[str, str]], rows: Sequence[tuple[int, int, str, str]], *, row_h: float = 58) -> Scene:
    """Who asks whom, in order from the top.

    Args:
        actors: Each one's name and icon, from left to right.
        rows: The asking actor and the asked one, counted from 0, what is said, and a tone. An actor's step of its own names it twice.
        row_h: The height of a step.
    """
    scene = Scene(130 + row_h * len(rows))
    apart = (scene.width - 220) / (len(actors) - 1)
    xs = [110 + apart * index for index in range(len(actors))]
    for x, (name, image) in zip(xs, actors, strict=True):
        scene.box(x - 105, 6, 210, 66, name, icon=image, size=20)
        scene.back.append(f'<path d="M{x},72 V{scene.height - 6}" stroke="{HAIR}" stroke-width="2"/>')
    for index, (source, target, said, tone) in enumerate(rows):
        y = 122 + index * row_h
        if source == target:
            scene.pill(xs[source], y - 8, said, tone=tone, size=18)
        else:
            scene.arrow([(xs[source], y), (xs[target], y)], tone=tone)
            middle = xs[source] + (apart if target > source else -apart) / 2
            ink = {"lit": MAGENTA, "other": BLUE, "faint": FAINT}.get(tone, INK)
            scene.text(middle, y - 12, said, SUB, weight=600, color=ink, anchor="middle", room=apart - 16)
    if len(rows) > MOST_CALLS:
        scene.errors.append(f"{len(rows)} steps, and {MOST_CALLS} is the most: split the sequence")
    return scene
