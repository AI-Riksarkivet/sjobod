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
            f'<path d="M3,2 L11,7 L3,12" fill="none" stroke="{MAGENTA}" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>'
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
