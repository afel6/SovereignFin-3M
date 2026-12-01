"""Gane-Sarson symbols for the data flow diagrams: process, data store, external entity."""

from drawing import LINE, LINE_WIDTH, MUTED, rect, text
from matplotlib.axes import Axes

PROCESS_FILL = "#F0FDF4"
ENTITY_FILL = "#EEF2FF"
ENTITY_SHADE = "#94A3B8"
STORE_FILL = "#FFF7ED"
ID_BAND_IN = 0.2  # the process number band at the top of a process
STORE_ID_IN = 0.3  # the store number compartment at the left of a store
SHADE_IN = 0.05  # the darker top and left edges of an external entity
DUPLICATE_IN = 0.06  # where a duplicate's marker line sits
NAME_PT = 7.2
ID_PT = 6.8


def process(ax: Axes, x: float, y: float, w: float, h: float, pid: str, name: str) -> None:
    """A process: rounded box, its number in a band at the top, its name below."""
    rect(ax, x, y, w, h, fill=PROCESS_FILL, rounded=0.08)
    band_y = y + h - ID_BAND_IN
    ax.plot([x, x + w], [band_y, band_y], color=LINE, lw=LINE_WIDTH, zorder=3)
    text(ax, x + w / 2, band_y + ID_BAND_IN / 2, pid, size=ID_PT, bold=True)
    text(ax, x + w / 2, y + (h - ID_BAND_IN) / 2, name, size=NAME_PT)


def process_reference(ax: Axes, x: float, y: float, w: float, h: float, label: str) -> None:
    """A sibling process of the parent level, drawn dashed where a lower level exchanges data."""
    rect(ax, x, y, w, h, fill="none", rounded=0.08, dashed=True)
    text(ax, x + w / 2, y + h / 2, label, size=NAME_PT, italic=True)


def store(
    ax: Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    sid: str,
    name: str,
    *,
    duplicate: bool = False,
) -> None:
    """A data store: open at the right, its number in a compartment at the left.

    A duplicate drawing of a store (to avoid crossing lines) has a second line at the left.
    """
    ax.fill([x, x + w, x + w, x], [y, y, y + h, y + h], color=STORE_FILL, zorder=2, lw=0)
    for xs, ys in (
        ([x, x + w], [y, y]),
        ([x, x + w], [y + h, y + h]),
        ([x, x], [y, y + h]),
        ([x + STORE_ID_IN, x + STORE_ID_IN], [y, y + h]),
    ):
        ax.plot(xs, ys, color=LINE, lw=LINE_WIDTH, zorder=3)
    if duplicate:
        ax.plot([x + DUPLICATE_IN] * 2, [y, y + h], color=LINE, lw=LINE_WIDTH, zorder=3)
    text(
        ax,
        x + STORE_ID_IN / 2 + (DUPLICATE_IN / 2 if duplicate else 0),
        y + h / 2,
        sid,
        size=ID_PT,
        bold=True,
    )
    text(ax, x + STORE_ID_IN + (w - STORE_ID_IN) / 2, y + h / 2, name, size=NAME_PT)


def entity(
    ax: Axes, x: float, y: float, w: float, h: float, name: str, *, duplicate: bool = False
) -> None:
    """An external entity: a box with darker top and left edges.

    A duplicate drawing of an entity has a short diagonal line in its lower-right corner.
    """
    rect(ax, x - SHADE_IN, y, w + SHADE_IN, h + SHADE_IN, fill=ENTITY_SHADE, edge=LINE)
    rect(ax, x, y, w, h, fill=ENTITY_FILL, edge=LINE)
    if duplicate:
        d = 3 * DUPLICATE_IN
        ax.plot([x + w - d, x + w], [y, y + d], color=LINE, lw=LINE_WIDTH, zorder=3)
    text(ax, x + w / 2, y + h / 2, name, size=NAME_PT, bold=True)


def legend(ax: Axes, x: float, y: float) -> None:
    """The notation key, written with its lower-left corner at (x, y)."""
    lines = (
        "Gane-Sarson notation: rounded box = process (number on top); open box = data store;",
        "shaded box = external entity; arrow = data flow. A store or entity drawn twice is",
        "marked (second line at the left of a store, corner stroke on an entity). An unlabelled",
        "flow to or from a store carries that store's records.",
    )
    text(ax, x, y, "\n".join(lines), size=6.3, ha="left", va="bottom", color=MUTED)
