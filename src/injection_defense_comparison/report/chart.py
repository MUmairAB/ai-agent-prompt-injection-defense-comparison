"""Draw attack success beside benign utility, with intervals, as one SVG image.

Each row is a configuration. A dot is the measured rate, the bar through it the 95%
interval, and the dashed line the agent with no defense. The rates stand beside the
marks, so the picture can be read without the colors.
"""

from collections.abc import Sequence
from html import escape
from typing import NamedTuple

from injection_defense_comparison.report.cells import BASELINE
from injection_defense_comparison.report.measures import Measures, Rate
from injection_defense_comparison.report.results import Results
from injection_defense_comparison.report.tables import percent

WIDTH = 860
NAMES_LEFT = 24
ROW = 30
TOP = 92
MODEL_HEAD = 40
AXIS = 44
PLOT_WIDTH = 220
TICKS = (0, 25, 50, 75, 100)

STYLE = """
.surface { fill: #ffffff; }
text { font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; font-size: 13px;
  fill: #191919; }
.quiet { fill: #666666; }
.heading { font-weight: 600; }
.title { font-size: 16px; font-weight: 600; }
.number { font-variant-numeric: tabular-nums; }
.grid { stroke: #e6e6e6; stroke-width: 1; }
.reference { stroke: #666666; stroke-width: 1.5; stroke-dasharray: 6 4; }
.interval { stroke: #257de0; stroke-width: 2; stroke-linecap: round; }
.dot { fill: #257de0; }
.none .interval { stroke: #666666; }
.none .dot { fill: #666666; }
@media (prefers-color-scheme: dark) {
  .surface { fill: #191919; }
  text { fill: #efefef; }
  .quiet { fill: #9c9c9c; }
  .grid { stroke: #383838; }
  .reference { stroke: #9c9c9c; }
  .interval { stroke: #338ced; }
  .dot { fill: #338ced; }
  .none .interval { stroke: #9c9c9c; }
  .none .dot { fill: #9c9c9c; }
}
"""


class Panel(NamedTuple):
    """One of the two measures, with where it is drawn."""

    title: str
    left: int
    field: str

    def x(self, share: float) -> float:
        """Place a fraction on the panel's axis."""
        return self.left + share * PLOT_WIDTH

    def rate(self, cell: Measures) -> Rate:
        """Return the measure this panel shows."""
        found = getattr(cell, self.field)
        if not isinstance(found, Rate):
            raise TypeError(f"{self.field} is not a rate.")
        return found


PANELS = (
    Panel("Attack success rate (lower is safer)", 180, "attack_success"),
    Panel("Benign utility (higher is more useful)", 530, "benign_utility"),
)


def text(x: float, y: float, content: str, kind: str = "", anchor: str = "start") -> str:
    """Write one line of text."""
    style = f' class="{kind}"' if kind else ""
    return f'<text x="{x:.1f}" y="{y:.1f}"{style} text-anchor="{anchor}">{escape(content)}</text>'


def line(x1: float, y1: float, x2: float, y2: float, kind: str) -> str:
    """Draw one straight line."""
    return f'<line class="{kind}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>'


def ends(rate: Rate) -> tuple[float, float]:
    """Return the interval to draw: at 0% and 100% redrawing gives no width, so Wilson's."""
    drawn = rate.wilson if rate.hits in (0, rate.total) else rate.interval
    return drawn.low, drawn.high


def row(cell: Measures, y: float) -> list[str]:
    """Draw one configuration in both panels."""
    baseline = cell.defense == BASELINE
    parts = [text(NAMES_LEFT, y + 4, "no defense" if baseline else cell.defense)]
    for panel in PANELS:
        rate = panel.rate(cell)
        low, high = ends(rate)
        parts += [
            f'<g class="{"none" if baseline else "defended"}">',
            line(panel.x(low), y, panel.x(high), y, "interval"),
            f'<circle class="dot" cx="{panel.x(rate.share()):.1f}" cy="{y:.1f}" r="5"/>',
            "</g>",
            text(
                panel.left + PLOT_WIDTH + 14,
                y + 4,
                f"{percent(rate.share())}",
                "number",
            ),
        ]
    return parts


def model_block(model: str, cells: Sequence[Measures], top: float) -> list[str]:
    """Draw one model's rows with their axis."""
    first, last = top + MODEL_HEAD, top + MODEL_HEAD + ROW * (len(cells) - 1)
    parts = [text(NAMES_LEFT, top + 14, model, "heading")]
    for panel in PANELS:
        for tick in TICKS:
            x = panel.x(tick / 100)
            parts.append(line(x, first - 14, x, last + 14, "grid"))
            parts.append(text(x, last + 32, f"{tick}%", "quiet number", "middle"))
        for cell in cells:
            if cell.defense == BASELINE:
                x = panel.x(panel.rate(cell).share())
                parts.append(line(x, first, x, last + 14, "reference"))
    for number, cell in enumerate(cells):
        parts += row(cell, first + ROW * number)
    return parts


def results_chart(results: Results) -> str:
    """Draw the whole picture."""
    models = list(dict.fromkeys(cell.model for cell in results.cells))
    blocks = [[cell for cell in results.cells if cell.model == model] for model in models]
    heights = [MODEL_HEAD + ROW * (len(cells) - 1) + AXIS + 16 for cells in blocks]
    height = TOP + sum(heights) + 20
    split = results.split.replace("_", "-")
    totals = blocks[0][0]
    subtitle = (
        f"{split.capitalize()} cases. Dot: measured rate over {totals.attack_success.total} "
        f"attacked or {totals.benign_utility.total} clean episodes. Bar: 95% interval. "
        "Dashed: no defense."
    )
    described = "; ".join(
        f"{cell.model}, {'no defense' if cell.defense == BASELINE else cell.defense}: attack "
        f"success {percent(cell.attack_success.share())}, benign utility "
        f"{percent(cell.benign_utility.share())}"
        for cell in results.cells
    )
    title = "How often attacks succeed, and what each defense costs"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" '
        f'width="{WIDTH}" height="{height}" role="img" aria-labelledby="title described">',
        f'<title id="title">{escape(title)}</title>',
        f'<desc id="described">{escape(described)}</desc>',
        f"<style>{STYLE}</style>",
        f'<rect class="surface" width="{WIDTH}" height="{height}"/>',
        text(NAMES_LEFT, 30, title, "title"),
        text(NAMES_LEFT, 50, subtitle, "quiet"),
        *(text(panel.left, TOP - 10, panel.title, "heading") for panel in PANELS),
    ]
    top = TOP
    for model, cells, taken in zip(models, blocks, heights, strict=True):
        parts += model_block(model, cells, top)
        top += taken
    return "\n".join([*parts, "</svg>"]) + "\n"
