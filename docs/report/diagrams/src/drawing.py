"""Matplotlib helpers shared by the diagrams drawn without PlantUML.

Coordinates are inches on the page, so a font size in points is its printed size when the
figure is shown at its own width.
"""

from collections.abc import Sequence
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

DPI = 200
INK = "#1F2937"
LINE = "#334155"
MUTED = "#475569"
WHITE = "#FFFFFF"
TEXT_PT = 7.5
LABEL_PT = 6.8
TITLE_PT = 10.5
LINE_WIDTH = 0.9
ARROW_SCALE = 8
TITLE_GAP_IN = 0.28
LINE_HEIGHT = 1.25  # line spacing as a multiple of the font size
POINTS_PER_INCH = 72
FORMATS = ("png", "svg")
Point = tuple[float, float]


def canvas(width: float, height: float, title: str) -> tuple[Figure, Axes]:
    """A blank page of width x height inches with the title at the top."""
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "DejaVu Sans"],
            "svg.fonttype": "none",
            "svg.hashsalt": "report-diagrams",
        }
    )
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes((0.0, 0.0, 1.0, 1.0))
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")
    ax.text(
        width / 2,
        height - TITLE_GAP_IN,
        title,
        ha="center",
        va="center",
        fontsize=TITLE_PT,
        weight="bold",
        color=INK,
    )
    return fig, ax


def save(fig: Figure, out_dir: Path, name: str) -> None:
    """Write name.png and name.svg into out_dir, with no time stamp in either."""
    for fmt in FORMATS:
        metadata = {"Date": None} if fmt == "svg" else {"Software": None}
        fig.savefig(out_dir / f"{name}.{fmt}", dpi=DPI, metadata=metadata)
    plt.close(fig)


def rect(
    ax: Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: str = WHITE,
    edge: str = LINE,
    rounded: float = 0.0,
    dashed: bool = False,
    lw: float = LINE_WIDTH,
) -> None:
    """A rectangle with its lower-left corner at (x, y)."""
    style = f"round,pad=0,rounding_size={rounded}" if rounded else "square,pad=0"
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=style,
            facecolor=fill,
            edgecolor=edge,
            linewidth=lw,
            linestyle="--" if dashed else "-",
            zorder=2,
        )
    )


def text(
    ax: Axes,
    x: float,
    y: float,
    content: str,
    *,
    size: float = TEXT_PT,
    bold: bool = False,
    ha: str = "center",
    va: str = "center",
    color: str = INK,
    italic: bool = False,
) -> None:
    ax.text(
        x,
        y,
        content,
        fontsize=size,
        weight="bold" if bold else "normal",
        style="italic" if italic else "normal",
        ha=ha,
        va=va,
        color=color,
        linespacing=LINE_HEIGHT,
        zorder=5,
    )


def text_height(lines: int, size: float = TEXT_PT) -> float:
    """The height in inches of `lines` lines of text at `size` points."""
    return lines * size * LINE_HEIGHT / POINTS_PER_INCH


def box(
    ax: Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    detail: str = "",
    *,
    fill: str = WHITE,
    size: float = TEXT_PT,
) -> None:
    """A rounded box with a bold title and smaller detail lines, centred as one block."""
    rect(ax, x, y, w, h, fill=fill, rounded=0.05)
    title_h = text_height(title.count("\n") + 1, size)
    detail_size = size - 0.7
    detail_h = text_height(detail.count("\n") + 1, detail_size) if detail else 0.0
    top = y + h / 2 + (title_h + detail_h) / 2
    text(ax, x + w / 2, top - title_h / 2, title, size=size, bold=True)
    if detail:
        text(ax, x + w / 2, top - title_h - detail_h / 2, detail, size=detail_size, color=MUTED)


def arrow(
    ax: Axes,
    points: Sequence[Point],
    label: str = "",
    *,
    at: Point | None = None,
    dashed: bool = False,
    size: float = LABEL_PT,
    ha: str = "center",
) -> None:
    """A polyline through `points` with an arrowhead at the last point and an optional label."""
    style = "--" if dashed else "-"
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    if len(points) > 2:
        ax.plot(xs[:-1], ys[:-1], color=LINE, lw=LINE_WIDTH, ls=style, zorder=3)
    ax.annotate(
        "",
        xy=points[-1],
        xytext=points[-2],
        arrowprops={
            "arrowstyle": "-|>",
            "color": LINE,
            "lw": LINE_WIDTH,
            "linestyle": style,
            "mutation_scale": ARROW_SCALE,
            "shrinkA": 0,
            "shrinkB": 0,
        },
        zorder=3,
    )
    if label:
        lx, ly = at if at is not None else _midpoint(points)
        ax.text(
            lx,
            ly,
            label,
            fontsize=size,
            ha=ha,
            va="center",
            color=INK,
            linespacing=LINE_HEIGHT,
            zorder=6,
            bbox={"facecolor": WHITE, "edgecolor": "none", "pad": 0.6},
        )


def _midpoint(points: Sequence[Point]) -> Point:
    """The middle of the longest segment, where a label sits by default."""
    pairs = list(zip(points, points[1:], strict=False))
    (x0, y0), (x1, y1) = max(pairs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    return (x0 + x1) / 2, (y0 + y1) / 2
