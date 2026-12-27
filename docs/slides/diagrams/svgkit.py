"""The drawing kit of the decks: white cards on pale panels, right-angle arrows, labels in pills.

A canvas is 1600 wide and is shown at about 0.7 of that, which puts a card's title near 19 px on the slide and the line
under it near 14 px, the smallest a room can read. A drawing holds its icons and fonts, so it looks the same everywhere.
Text is measured with Open Sans's own glyph widths, and `Diagram.save` refuses a drawing whose text does not fit.
"""

import base64
import itertools
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Final, cast


HERE: Final = Path(__file__).parent
FONTS: Final = HERE.parent / "theme" / "fonts"
WIDTHS: Final[dict[str, dict[str, float]]] = cast("dict[str, dict[str, float]]", json.loads((HERE / "opensans-widths.json").read_text()))

MAGENTA, INK, MUTED, RED = "#b44b6f", "#1f1a1c", "#6d6265", "#a3243b"
TINT, NEUTRAL, BAD_TINT = "#f8e9ef", "#f1ecee", "#fbe7eb"
HAIR, PANEL, LABEL, DOTTED = "#e4d9dd", "#f7f3f4", "#574d50", "#b3a7ab"

TITLE, SUB, GROUP, PILL = 27, 20, 21, 18
CARD_H, TILE, ICON = 96, 60, 36
#: Air between an arrowhead and its card.
GAP = 6

type Point = tuple[float, float]


def text_width(text: str, size: float, weight: int = 400) -> float:
    """The width of `text` in pixels; a character the table lacks counts as a wide one."""
    table = WIDTHS[str(weight)]
    return sum(table.get(char, 0.6) for char in text) * size


def icon(name: str, color: str) -> str:
    """The SVG of the icon `name`, drawn in `color`."""
    drawn = (HERE / "icons" / f"{name}.svg").read_text()
    return drawn.replace('stroke="currentColor"', f'stroke="{color}"').replace('stroke-width="2"', 'stroke-width="1.6"')


def icon_uri(name: str, color: str) -> str:
    """The same icon as a data URI."""
    return "data:image/svg+xml;base64," + base64.b64encode(icon(name, color).encode()).decode()


def esc(text: str) -> str:
    """`text` as it is written inside an SVG element."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tall_height(sub: str) -> int:
    """The height of a tall card with `sub`, of none to two lines."""
    return 146 + 30 * (len(sub.split("\n")) if sub else 0)


def look(*, strong: bool, bad: bool, outside: bool) -> tuple[str, str, str]:
    """A card's border colour, its icon tile's colour and its icon's colour."""
    if strong:
        return MAGENTA, MAGENTA, "#ffffff"
    if bad:
        return RED, BAD_TINT, RED
    if outside:
        return HAIR, NEUTRAL, MUTED
    return HAIR, TINT, MAGENTA


class Diagram:
    """One drawing. Cards lie in front of panels and arrows."""

    def __init__(self, width: float, height: float) -> None:
        self.width, self.height = width, height
        self.back: list[str] = []
        self.front: list[str] = []
        self.errors: list[str] = []

    def fits(self, text: str, size: float, weight: int, room: float) -> None:
        """Note an error for `save` when `text` is wider than `room`."""
        need = text_width(text, size, weight)
        if need > room:
            self.errors.append(f"{text!r} needs {need:.0f} px and has {room:.0f}")

    def text(self, x: float, y: float, text: str, size: float, *, weight: int = 400, color: str = INK, middle: bool = False) -> None:
        """A line of text with its baseline at `y`, starting at `x` or centred on it."""
        anchor = ' text-anchor="middle"' if middle else ""
        self.front.append(f'<text x="{x}" y="{y}"{anchor} font-size="{size}" font-weight="{weight}" fill="{color}">{esc(text)}</text>')

    def halo(self, x: float, y: float, text: str, size: float, *, weight: int = 400, color: str = INK, middle: bool = False) -> None:
        """A line of text as `text` writes it, on a white outline that keeps it readable over a line."""
        anchor = ' text-anchor="middle"' if middle else ""
        self.front.append(
            f'<text x="{x}" y="{y}"{anchor} font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'stroke="#ffffff" stroke-width="6" stroke-linejoin="round" paint-order="stroke">{esc(text)}</text>'
        )

    def state(self, x: float, y: float, w: float, name: str, sub: str = "", *, strong: bool = False, bad: bool = False, end: bool = False) -> None:
        """A state of a row or an object, 74 high: its stored value `name`, and one line on what it means. `end` marks a last one."""
        color = RED if bad else MAGENTA
        fill, ink, quiet = (color, "#ffffff", "#ffffff") if strong or bad else ("#ffffff", INK, MUTED)
        self.front.append(f'<rect x="{x}" y="{y}" width="{w}" height="74" rx="37" fill="{fill}" stroke="{color}" stroke-width="2.5"/>')
        if end:
            self.front.append(f'<rect x="{x + 5}" y="{y + 5}" width="{w - 10}" height="64" rx="32" fill="none" stroke="{quiet}" stroke-width="1.5"/>')
        self.fits(name, 23, 600, w - 40)
        self.text(x + w / 2, y + (34 if sub else 45), name, 23, weight=600, color=ink, middle=True)
        if sub:
            self.fits(sub, 16, 400, w - 40)
            self.text(x + w / 2, y + 56, sub, 16, color=quiet, middle=True)

    def group(self, x: float, y: float, w: float, h: float, label: str, name: str = "", *, outside: bool = False) -> None:
        """A pale panel with its label at the top left. `outside` draws a dotted outline, for what is not Sjöbod's."""
        shape = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20" '
        if outside:
            self.back.append(f'{shape}fill="none" stroke="{DOTTED}" stroke-width="2" stroke-dasharray="2 8" stroke-linecap="round"/>')
        else:
            self.back.append(f'{shape}fill="{PANEL}"/>')
        left = x + 24
        if name:
            self.back.append(f'<image href="{icon_uri(name, MUTED)}" x="{x + 22}" y="{y + 15}" width="26" height="26"/>')
            left += 36
        self.fits(label, GROUP, 600, x + w - 16 - left)
        self.back.append(f'<text x="{left}" y="{y + 36}" font-size="{GROUP}" font-weight="600" fill="{LABEL}">{esc(label)}</text>')

    def _frame(self, x: float, y: float, w: float, h: float, border: str) -> None:
        width, shadow = (1.5, "shadow") if border == HAIR else (3, "glow" if border == MAGENTA else "shadow")
        self.front.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#ffffff" stroke="{border}" stroke-width="{width}" filter="url(#{shadow})"/>'
        )

    def _tile(self, x: float, y: float, name: str, fill: str, color: str) -> None:
        self.front.append(f'<rect x="{x}" y="{y}" width="{TILE}" height="{TILE}" rx="14" fill="{fill}"/>')
        inset = (TILE - ICON) / 2
        self.front.append(f'<image href="{icon_uri(name, color)}" x="{x + inset}" y="{y + inset}" width="{ICON}" height="{ICON}"/>')

    def _badge(self, x: float, y: float, number: int | None) -> None:
        if number is not None:
            self.front.append(f'<circle cx="{x + 8}" cy="{y + 8}" r="18" fill="{MAGENTA}"/>')
            self.text(x + 8, y + 15, str(number), 20, weight=600, color="#ffffff", middle=True)

    def card(
        self,
        x: float,
        y: float,
        w: float,
        title: str,
        sub: str,
        name: str,
        *,
        strong: bool = False,
        bad: bool = False,
        outside: bool = False,
        n: int | None = None,
    ) -> None:
        """A wide card of height `CARD_H`: the icon `name` at the left, `title` and one short line beside it."""
        border, fill, color = look(strong=strong, bad=bad, outside=outside)
        self._frame(x, y, w, CARD_H, border)
        self._tile(x + 18, y + (CARD_H - TILE) / 2, name, fill, color)
        left = x + 36 + TILE
        room = x + w - 14 - left
        middle = y + CARD_H / 2
        self.fits(title, TITLE, 600, room)
        self.text(left, middle - 4 if sub else middle + 10, title, TITLE, weight=600, color=RED if bad else INK)
        if sub:
            self.fits(sub, SUB, 400, room)
            self.text(left, middle + 25, sub, SUB, color=MUTED)
        self._badge(x, y, n)

    def tall(
        self,
        x: float,
        y: float,
        w: float,
        title: str,
        sub: str,
        name: str,
        *,
        strong: bool = False,
        bad: bool = False,
        outside: bool = False,
        n: int | None = None,
    ) -> None:
        """A narrow card: the icon `name` on top, then `title`, then up to two short lines."""
        border, fill, color = look(strong=strong, bad=bad, outside=outside)
        self._frame(x, y, w, tall_height(sub), border)
        centre = x + w / 2
        self._tile(centre - TILE / 2, y + 22, name, fill, color)
        self.fits(title, TITLE, 600, w - 28)
        self.text(centre, y + 122, title, TITLE, weight=600, color=RED if bad else INK, middle=True)
        for index, line in enumerate(sub.split("\n") if sub else []):
            self.fits(line, SUB, 400, w - 28)
            self.text(centre, y + 152 + index * 28, line, SUB, color=MUTED, middle=True)
        self._badge(x, y, n)

    def arrow(self, points: Sequence[Point], label: str = "", at: Point | None = None, *, dashed: bool = False, head: bool = True) -> None:
        """A right-angle path through `points` with rounded bends. `label` lies on `at`, or on the longest segment."""
        for (ax, ay), (bx, by) in itertools.pairwise(points):
            if ax != bx and ay != by:
                self.errors.append(f"a diagonal arrow, {(ax, ay)} to {(bx, by)}")
        radius = 14
        path = f"M{points[0][0]},{points[0][1]}"
        for (ax, ay), (bx, by), (cx, cy) in zip(points, points[1:], points[2:], strict=False):
            ux, uy = (bx > ax) - (bx < ax), (by > ay) - (by < ay)
            vx, vy = (cx > bx) - (cx < bx), (cy > by) - (cy < by)
            path += f" L{bx - ux * radius},{by - uy * radius} Q{bx},{by} {bx + vx * radius},{by + vy * radius}"
        path += f" L{points[-1][0]},{points[-1][1]}"
        self.back.append(f'<circle cx="{points[0][0]}" cy="{points[0][1]}" r="4.5" fill="{MAGENTA}"/>')
        dash = ' stroke-dasharray="9 8"' if dashed else ""
        marker = ' marker-end="url(#head)"' if head else ""
        self.back.append(f'<path d="{path}" fill="none" stroke="{MAGENTA}" stroke-width="2.75" stroke-linecap="round"{marker}{dash}/>')
        if label:
            a, b = max(itertools.pairwise(points), key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
            self.pill(at or ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), label)

    def pill(self, centre: Point, label: str) -> None:
        """A small rounded label around `centre`."""
        x, y = centre
        w = text_width(label, PILL, 600) + 26
        self.front.append(f'<rect x="{x - w / 2}" y="{y - 17}" width="{w}" height="34" rx="17" fill="#ffffff" stroke="{HAIR}" stroke-width="1.5"/>')
        self.text(x, y + 6, label, PILL, weight=600, color=MUTED, middle=True)

    def row(self, y: float, cards: Sequence[tuple[str, str, str]], *, strong: int | None = None, numbered: bool = False, gap: float = 48) -> list[Point]:
        """Tall cards across the canvas, joined by arrows. Each is a title, up to two lines and an icon.

        Returns the middle of each card's bottom edge.
        """
        w = (self.width - 48 - gap * (len(cards) - 1)) / len(cards)
        height = max(tall_height(sub) for _, sub, _ in cards)
        bottoms: list[Point] = []
        for index, (title, sub, name) in enumerate(cards):
            x = 24 + index * (w + gap)
            self.tall(x, y, w, title, sub, name, strong=index == strong, n=index + 1 if numbered else None)
            bottoms.append((x + w / 2, y + tall_height(sub)))
            if index:
                self.arrow([(x - gap, y + height / 2), (x - GAP, y + height / 2)])
        return bottoms

    def save(self, path: Path) -> None:
        """Write the drawing.

        Raises:
            ValueError: A text does not fit its card, or an arrow runs diagonally.
        """
        if self.errors:
            raise ValueError(f"{path.name}: " + "; ".join(self.errors))
        faces = "".join(
            f'@font-face{{font-family:"Open Sans";font-weight:{weight};src:url("data:font/woff2;base64,'
            f'{base64.b64encode((FONTS / f"OpenSans-{face}.woff2").read_bytes()).decode()}") format("woff2");}}'
            for face, weight in (("Regular", 400), ("SemiBold", 600))
        )
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" width="{self.width}" height="{self.height}" '
            f'font-family="Open Sans, sans-serif"><style>{faces}</style><defs>'
            '<filter id="shadow" x="-10%" y="-20%" width="120%" height="160%">'
            '<feDropShadow dx="0" dy="3" stdDeviation="6" flood-color="#3a1f2a" flood-opacity="0.10"/></filter>'
            '<filter id="glow" x="-20%" y="-40%" width="140%" height="200%">'
            f'<feDropShadow dx="0" dy="4" stdDeviation="10" flood-color="{MAGENTA}" flood-opacity="0.30"/></filter>'
            '<marker id="head" viewBox="0 0 14 14" refX="11" refY="7" markerWidth="14" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto">'
            f'<path d="M3,2 L11,7 L3,12" fill="none" stroke="{MAGENTA}" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round"/></marker>'
            '<marker id="headbad" viewBox="0 0 14 14" refX="11" refY="7" markerWidth="14" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto">'
            f'<path d="M3,2 L11,7 L3,12" fill="none" stroke="{RED}" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>'
            f'<rect width="{self.width}" height="{self.height}" fill="#ffffff"/>{"".join(self.back)}{"".join(self.front)}</svg>'
        )


def wrap(text: str, width: float, size: float) -> list[str]:
    """`text` broken into lines no wider than `width`."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        longer = f"{line} {word}".strip()
        if line and text_width(longer, size) > width:
            lines.append(line)
            line = word
        else:
            line = longer
    return [*lines, line] if line else lines


def steps(path: Path, actors: dict[str, tuple[str, bool]], rows: Sequence[tuple[str, str, str]], *, width: float = 1280) -> None:
    """Draw a sequence as numbered rows: who acts, on whom, and what happens.

    Args:
        path: The SVG to write.
        actors: Each actor's icon, and whether it is outside Sjöbod.
        rows: The acting actor, the one acted on (the same name for a step of its own) and the sentence.
        width: The canvas, which a slide scales to fit; a narrower one gives larger text.
    """
    chip, line_height, size = 230, 30, 22
    left = 48 + 52 + chip + 44 + chip + 28
    texts = [wrap(text, width - 48 - left, size) for _, _, text in rows]
    heights = [max(62, len(lines) * line_height + 26) for lines in texts]
    diagram = Diagram(width, sum(heights) + 40)
    diagram.back.append(f'<rect x="24" y="4" width="{width - 48}" height="{sum(heights) + 32}" rx="20" fill="{PANEL}"/>')

    def draw_chip(x: float, y: float, actor: str) -> None:
        name, outside = actors[actor]
        diagram.front.append(f'<rect x="{x}" y="{y - 22}" width="{chip}" height="44" rx="12" fill="{NEUTRAL if outside else TINT}"/>')
        diagram.front.append(f'<image href="{icon_uri(name, MUTED if outside else MAGENTA)}" x="{x + 10}" y="{y - 13}" width="26" height="26"/>')
        diagram.fits(actor, 20, 600, chip - 54)
        diagram.text(x + 44, y + 7, actor, 20, weight=600)

    y = 20.0
    for index, ((source, target, _), lines, height) in enumerate(zip(rows, texts, heights, strict=True)):
        middle = y + height / 2
        diagram.front.append(f'<circle cx="66" cy="{middle}" r="17" fill="{MAGENTA}"/>')
        diagram.text(66, middle + 7, str(index + 1), 18, weight=600, color="#ffffff", middle=True)
        draw_chip(100, middle, source)
        if target != source:
            diagram.arrow([(100 + chip + 6, middle), (100 + chip + 44 - GAP, middle)])
            draw_chip(100 + chip + 44, middle, target)
        for offset, line in enumerate(lines):
            diagram.text(left, middle - (len(lines) - 1) * line_height / 2 + 8 + offset * line_height, line, size)
        y += height
        if index < len(rows) - 1:
            diagram.back.append(f'<line x1="48" y1="{y}" x2="{width - 48}" y2="{y}" stroke="{HAIR}" stroke-width="1.5"/>')
    diagram.save(path)


class Message:
    """One row of a `sequence`. The same actor as `source` and `target` is a step of its own."""

    def __init__(self, source: str, target: str, text: str, detail: str = "", *, reply: bool = False, strong: bool = False, bad: bool = False) -> None:
        """`detail` is a quiet line under the arrow, `reply` draws it dashed, `strong` on a tint, and `bad` red."""
        self.source, self.target, self.text, self.detail = source, target, text, detail
        self.reply, self.strong, self.bad = reply, strong, bad


SEQUENCE_TEXT, SEQUENCE_DETAIL = 20, 17


def _own_step(d: Diagram, row: Message, x: float, y: float, line: float, height: float) -> None:
    """A step an actor takes by itself: a bar on its lifeline, with the text to the right of it, or to the left at the edge."""
    color = RED if row.bad else MAGENTA
    d.front.append(f'<rect x="{x - 7}" y="{y + 10}" width="14" height="{height - 18}" rx="4" fill="{color}"/>')
    need = max(text_width(row.text, SEQUENCE_TEXT, 600), text_width(row.detail, SEQUENCE_DETAIL)) + 12
    right = x + 18 + need < d.width - 20
    if not right and x - 38 < need:
        d.errors.append(f"{row.text!r} needs {need:.0f} px beside {row.source}")
    left = x + 18 if right else x - 18 - need
    d.halo(left, line - 8, row.text, SEQUENCE_TEXT, weight=600, color=color if row.bad else INK)
    if row.detail:
        d.halo(left, line + 14, row.detail, SEQUENCE_DETAIL, color=MUTED)


def _sent(d: Diagram, row: Message, a: float, b: float, line: float) -> None:
    """A message from the lifeline at `a` to the one at `b`."""
    color = RED if row.bad else MAGENTA
    need, room = max(text_width(row.text, SEQUENCE_TEXT, 600), text_width(row.detail, SEQUENCE_DETAIL)) + 12, abs(a - b)
    if need > room:
        d.errors.append(f"{row.text!r} needs {need:.0f} px between {row.source} and {row.target}, which are {room:.0f} apart")
    dash, marker = ' stroke-dasharray="7 6"' if row.reply else "", "headbad" if row.bad else "head"
    tip = b - 5 if b > a else b + 5
    d.front.append(f'<path d="M{a},{line} L{tip},{line}" fill="none" stroke="{color}" stroke-width="2.5"{dash} marker-end="url(#{marker})"/>')
    d.halo((a + b) / 2, line - 9, row.text, SEQUENCE_TEXT, weight=600, color=color if row.bad else INK, middle=True)
    if row.detail:
        d.halo((a + b) / 2, line + 20, row.detail, SEQUENCE_DETAIL, color=MUTED, middle=True)


def sequence(path: Path, actors: Sequence[tuple[str, str, bool]], rows: Sequence[Message | str], *, width: float = 1600, row_height: float = 54) -> None:
    """Draw lifelines with the messages between them, in time order from the top.

    Args:
        path: The SVG to write.
        actors: Each lifeline's name, icon, and whether it is outside Sjöbod.
        rows: A message, or a text alone for a band across all lifelines that names the phase below it.
        width: The canvas, which a slide scales to fit.
        row_height: The height of a message without a detail.
    """
    d = Diagram(width, 0)
    column = (width - 40) / len(actors)
    centres = {name: 20 + column * (index + 0.5) for index, (name, _, _) in enumerate(actors)}
    y = 84.0
    for row in rows:
        if isinstance(row, str):
            d.back.append(f'<rect x="20" y="{y}" width="{width - 40}" height="32" rx="8" fill="{TINT}"/>')
            d.fits(row, 17, 600, width - 80)
            d.text(38, y + 22, row, 17, weight=600, color=MAGENTA)
            y += 42
            continue
        height, line = row_height + (20 if row.detail else 0), y + row_height - 16
        if row.strong:
            d.back.append(f'<rect x="20" y="{y}" width="{width - 40}" height="{height}" rx="8" fill="{NEUTRAL}"/>')
        if row.source == row.target:
            _own_step(d, row, centres[row.source], y, line, height)
        else:
            _sent(d, row, centres[row.source], centres[row.target], line)
        y += height
    d.height = y + 14
    lines = [f'<line x1="{x}" y1="62" x2="{x}" y2="{d.height - 6}" stroke="{DOTTED}" stroke-width="2" stroke-dasharray="3 6"/>' for x in centres.values()]
    d.back.extend(lines)
    for name, icon_name, outside in actors:
        x, w = centres[name], min(column - 14, text_width(name, 20, 600) + 74)
        d.fits(name, 20, 600, w - 58)
        d.front.append(f'<rect x="{x - w / 2}" y="8" width="{w}" height="50" rx="12" fill="{NEUTRAL if outside else TINT}"/>')
        d.front.append(f'<image href="{icon_uri(icon_name, MUTED if outside else MAGENTA)}" x="{x - w / 2 + 12}" y="19" width="28" height="28"/>')
        d.text(x - w / 2 + 48, 40, name, 20, weight=600)
    d.save(path)


class Span:
    """A stretch of time in a lane of a `timeline`, or a moment where `end` is `None`."""

    def __init__(self, start: float, end: float | None, label: str, *, strong: bool = False, bad: bool = False, below: bool = False) -> None:
        """`below` puts a moment's label under its mark and not over it, where two marks lie close."""
        self.start, self.end, self.label = start, end, label
        self.strong, self.bad, self.below = strong, bad, below


def timeline(
    path: Path, lanes: Sequence[tuple[str, Sequence[Span]]], ticks: Sequence[tuple[float, str]], *, width: float = 1600, lane_height: float = 84
) -> None:
    """Draw lanes over one time axis, which runs from the first tick to the last."""
    name_w, top = 250.0, 16.0
    d = Diagram(width, top + lane_height * len(lanes) + 50)
    first, last = ticks[0][0], ticks[-1][0]

    def at(moment: float) -> float:
        return name_w + 20 + (width - name_w - 90) * (moment - first) / (last - first)

    bottom = top + lane_height * len(lanes)
    for moment, label in ticks:
        d.back.append(f'<line x1="{at(moment)}" y1="{top}" x2="{at(moment)}" y2="{bottom}" stroke="{HAIR}" stroke-width="1.5"/>')
        d.text(at(moment), bottom + 28, label, 18, color=MUTED, middle=True)
    for index, (name, spans) in enumerate(lanes):
        y = top + index * lane_height
        d.back.append(f'<line x1="20" y1="{y + lane_height}" x2="{width - 20}" y2="{y + lane_height}" stroke="{HAIR}" stroke-width="1.5"/>')
        d.fits(name, 20, 600, name_w - 24)
        d.text(24, y + lane_height / 2 + 7, name, 20, weight=600)
        for span in spans:
            color = RED if span.bad else MAGENTA
            x = at(span.start)
            if span.end is None:
                middle = y + (lane_height * 0.36 if span.below else lane_height * 0.68)
                d.front.append(f'<circle cx="{x}" cy="{middle}" r="8" fill="{color}"/>')
                half = text_width(span.label, 17, 600) / 2
                centre = min(max(x, name_w + half), width - 20 - half)
                d.halo(centre, middle + (30 if span.below else -16), span.label, 17, weight=600, color=color if span.bad else INK, middle=True)
                continue
            w = at(span.end) - x
            fill, ink = (color, "#ffffff") if span.strong or span.bad else (TINT, INK)
            d.front.append(f'<rect x="{x}" y="{y + 18}" width="{w}" height="{lane_height - 36}" rx="8" fill="{fill}"/>')
            d.fits(span.label, 17, 600, w - 12)
            d.text(x + w / 2, y + lane_height / 2 + 6, span.label, 17, weight=600, color=ink, middle=True)
    d.save(path)


def bars(path: Path, rows: Sequence[tuple[str, float, str]], *, width: float = 1280, strong: int | None = None, name_w: float = 400) -> None:
    """Draw measured numbers as bars from zero, each with its name at the left and its value written at its end."""
    row_h = 58.0
    d = Diagram(width, row_h * len(rows) + 16)
    most = max(value for _, value, _ in rows) or 1
    room = width - name_w - 60 - max(text_width(label, 21, 600) for _, _, label in rows)
    for index, (name, value, label) in enumerate(rows):
        y = 8 + index * row_h
        d.fits(name, 20, 400, name_w - 30)
        d.text(24, y + 36, name, 20)
        w = max(room * value / most, 3)
        d.front.append(f'<rect x="{name_w}" y="{y + 10}" width="{w}" height="38" rx="4" fill="{MAGENTA if strong in (None, index) else DOTTED}"/>')
        d.text(name_w + w + 14, y + 36, label, 21, weight=600)
    d.save(path)
