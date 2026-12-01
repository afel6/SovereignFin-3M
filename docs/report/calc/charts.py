"""Gantt chart, PERT activity-on-node network and WBS tree as PNG files.

Each chart is drawn at the width it is printed at, so every font size here is its printed size:
the Gantt chart and the WBS tree fill the 16 cm text column of a portrait A4 page, the PERT
network a landscape A4 page 24 cm wide. No text is smaller than TEXT_PT points.
"""

import math
import textwrap
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
from matplotlib.textpath import TextToPath  # noqa: E402

from docs.report.calc import pert  # noqa: E402

DPI = 300
DONE = "#9aa5b1"
PLANNED = "#2f6db5"
CRITICAL = "#c0392b"
INK = "#1f2933"
PAPER = "#ffffff"
GRID = "#d9dee3"
METADATA = {"Software": None}
PT_PER_CM = 72 / 2.54
PORTRAIT_CM = 16.0  # Gantt chart and WBS tree: width printed on a portrait A4 page
LANDSCAPE_CM = 24.0  # PERT network: width printed on a landscape A4 page
TEXT_PT = 7.5  # the smallest text, in points at the printed width
TITLE_PT = 9.0
LINE_EM = 1.2  # height of one line of text, in font sizes
MARGIN = 4.0  # points of paper around a chart
PAD = 3.0  # points between a box's edge and its text
GAP = 6.0  # points between two boxes
MAX_DATE_TICKS = 16  # date labels the 16 cm Gantt chart holds side by side
GANTT_ROW_PT = 12.0
GANTT_FRAME_PT = 80.0  # points for the title, the status line labels and the date labels
BAND_COLUMNS = 7  # network levels side by side on the 24 cm page
BAND_GAP = 20.0  # points between the network's two bands; the links between them run here
BUS = 14.0  # points left of the network for the links into its second band
WBS_PER_ROW = 4  # level-1 elements side by side on the 16 cm page
INDENT = 9.0  # points a work package sits right of its element's edge
LINK = 10.0  # points of line between an element and the bar that joins it to the project
TRUNK = 8.0  # points left of the WBS rows for the line that joins them
BORDER_PT = 1  # points kept clear for a box's border beside its text
BAR_ROWS = 0.6  # height of a Gantt bar, in rows (one row per activity)
STATUS_ROW = -1.7  # row of the status line's label, above the first activity (row 0)
DEADLINE_ROW = -0.9  # row of the deadline's label
GANTT_TOP = -2.2  # row at the top edge of the Gantt plot, above both labels
GANTT_FOOT = 0.4  # rows the Gantt plot stops short of a whole empty row under the last bar
NAME_CHARS = 58  # an activity name longer than this is shortened in the Gantt row labels
_MEASURE = TextToPath()
CENTRED = {"ha": "center", "va": "center", "fontsize": TEXT_PT, "zorder": 3, "parse_math": False}


def _save(fig: plt.Figure, path: Path) -> None:
    try:
        fig.savefig(path, dpi=DPI, facecolor=PAPER, metadata=METADATA)
    finally:
        plt.close(fig)


def _critical(row: dict) -> bool:
    return abs(row["slack"]) < pert.EPS


def day_label(day: date) -> str:
    """A date as "6 Dec": the day without a leading zero and the short month name."""
    return f"{day.day} {day:%b}"


def _tick_step(result: dict) -> int:
    """Days between date ticks: every day, or fewer ticks when the chart spans many days."""
    shown = max(result["length"], result["deadline"])
    return max(1, math.ceil(shown / MAX_DATE_TICKS))


def _text_width(text: str, size: float) -> float:
    """Width in points of one line of text in the charts' font."""
    width, _, _ = _MEASURE.get_text_width_height_descent(text, FontProperties(size=size), False)
    return width


def _wrap(text: str, size: float, width: float) -> str:
    """The words of text in lines no wider than width points; a word is never split."""
    lines: list[str] = []
    for word in text.split():
        joined = f"{lines[-1]} {word}" if lines else word
        if lines and _text_width(joined, size) <= width:
            lines[-1] = joined
        else:
            lines.append(word)
    return "\n".join(lines)


def _box_height(text: str) -> float:
    return (text.count("\n") + 1) * LINE_EM * TEXT_PT + 2 * PAD


def _page(width_cm: float) -> tuple[plt.Figure, plt.Axes]:
    """A figure width_cm wide whose axes fill it, one data unit per point, y growing downwards."""
    fig = plt.figure(figsize=(width_cm / 2.54, width_cm / 2.54), dpi=DPI)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, width_cm * PT_PER_CM)
    ax.axis("off")
    return fig, ax


def _fit_height(fig: plt.Figure, ax: plt.Axes, bottom: float) -> None:
    """Ends the figure a margin below bottom, keeping one data unit per point."""
    height = bottom + MARGIN
    fig.set_size_inches(fig.get_size_inches()[0], height / 72)
    ax.set_ylim(height, 0)


def _rect(ax: plt.Axes, corner: tuple[float, float], size: tuple[float, float], **style) -> None:
    patch = FancyBboxPatch(corner, *size, boxstyle="round,pad=0,rounding_size=2", zorder=2)
    patch.update(style)
    ax.add_patch(patch)


def gantt(result: dict, path: Path) -> None:
    """Bars from each activity's early start to early finish on the working-day calendar."""
    rows, days = result["rows"], result["days"]
    height_in = (len(rows) * GANTT_ROW_PT + GANTT_FRAME_PT) / 72
    fig, ax = plt.subplots(figsize=(PORTRAIT_CM / 2.54, height_in), dpi=DPI)
    for y, row in enumerate(rows):
        start = pert.to_datetime(row["es"], days)
        width = pert.to_datetime(row["ef"], days, end=True) - start
        color = DONE if "actual" in row else PLANNED
        edge = CRITICAL if _critical(row) else color
        if row["te"] == 0:
            ax.plot(start, y, marker="D", color=edge, markersize=6)
        else:
            ax.barh(y, width, left=start, height=BAR_ROWS, color=color, edgecolor=edge, linewidth=1)
    for off in result["off"]:
        ax.axvspan(off, off + pert.ONE_DAY, color=GRID, alpha=0.6, zorder=0)
    status = pert.to_datetime(result["status"], days)
    deadline = pert.to_datetime(result["deadline"], days)
    ax.axvline(status, color=INK, linestyle="--", linewidth=0.8)
    ax.axvline(deadline, color=CRITICAL, linestyle="--", linewidth=1)
    status_day = day_label(result["status_date"])
    status_text = f" status {status_day}"
    deadline_text = f"deadline {day_label(result['deadline_date'])} "
    label = {"fontsize": TEXT_PT, "va": "center"}
    ax.text(status, STATUS_ROW, status_text, color=INK, **label)
    ax.text(deadline, DEADLINE_ROW, deadline_text, color=CRITICAL, ha="right", **label)
    labels = [f"{r['wbs']} {r['id']}  {textwrap.shorten(r['name'], NAME_CHARS)}" for r in rows]
    ax.set_yticks(range(len(rows)), labels, fontsize=TEXT_PT, parse_math=False)
    ax.set_ylim(len(rows) - GANTT_FOOT, GANTT_TOP)
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=_tick_step(result)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    ax.tick_params(axis="x", labelsize=TEXT_PT, rotation=90)
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    title = f"Gantt chart: actual dates to {status_day}, PERT expected times after"
    fig.suptitle(title, fontsize=TITLE_PT, y=1 - MARGIN / (height_in * 72), va="top")
    ax.legend(
        handles=[
            plt.Rectangle((0, 0), 1, 1, color=DONE, label="done (git log dates)"),
            plt.Rectangle((0, 0), 1, 1, color=PLANNED, label="planned (te)"),
            plt.Rectangle((0, 0), 1, 1, fill=False, edgecolor=CRITICAL, label="critical (slack 0)"),
        ],
        loc="lower left",
        fontsize=TEXT_PT,
    )
    fig.tight_layout(pad=0.3, rect=(0, 0, 1, 1 - PAD / (height_in * 72)))  # gap under the title
    _save(fig, path)


def _levels(rows: list[dict]) -> dict[str, int]:
    by_id = {r["id"]: r for r in rows}
    level: dict[str, int] = {}
    for act_id in pert.topological_order(by_id):
        level[act_id] = 1 + max((level[p] for p in by_id[act_id]["preds"]), default=-1)
    return level


def _split(rows: list[dict], level: dict[str, int]) -> int:
    """The network's first level in its second band (past the last level when one band holds all):
    after the level that leaves the fewest activities with links into the second band."""
    count = max(level.values()) + 1
    if count <= BAND_COLUMNS:
        return count

    def senders(split: int) -> int:
        return len({p for r in rows for p in r["preds"] if level[p] < split <= level[r["id"]]})

    # ponytail: two bands at most; past 2 x BAND_COLUMNS levels the second band holds more levels
    # than the 24 cm page fits, so its boxes overlap. Add a third band if a schedule gets that long.
    starts = range(max(1, count - BAND_COLUMNS), min(count - 1, BAND_COLUMNS) + 1)
    return min(starts or [BAND_COLUMNS], key=lambda s: (senders(s), abs(2 * s - count)))


def _slots(rows: list[dict], level: dict[str, int], lv: int, path: list[str]) -> dict[str, int]:
    """Rows of one level's activities, 0 the middle of the band: the critical-path activity on it,
    the others in order, half above and half below, so the middle stays free for the path."""
    ids = [r["id"] for r in rows if level[r["id"]] == lv]
    others = [i for i in ids if i not in path]
    above = len(others) // 2
    below = {i: n - above + (n >= above) for n, i in enumerate(others)}
    return {**{i: 0 for i in ids if i in path}, **below}


def _network_layout(
    rows: list[dict], path: list[str], node: tuple[float, float], top: float
) -> dict:
    """Node centres, levels left to right; the levels from the split on form a second band below."""
    level = _levels(rows)
    split = _split(rows, level)
    count = max(level.values()) + 1
    bands = [b for b in (range(0, split), range(split, count)) if b]
    columns = max(len(b) for b in bands)
    pitch = (LANDSCAPE_CM * PT_PER_CM - 2 * MARGIN - BUS - node[0]) / max(columns - 1, 1)
    step = node[1] + GAP
    spots, band_top, gaps = {}, top, []
    for band in bands:
        slots = {k: v for lv in band for k, v in _slots(rows, level, lv, path).items()}
        low = min(slots.values())
        for act_id, slot in slots.items():
            x = MARGIN + BUS + node[0] / 2 + (level[act_id] - band.start) * pitch
            spots = {**spots, act_id: (x, band_top + node[1] / 2 + (slot - low) * step)}
        band_top += (max(slots.values()) - low + 1) * step - GAP + BAND_GAP
        gaps.append(band_top - BAND_GAP / 2)
    return {"spots": spots, "level": level, "split": split, "gap": gaps[0], "bottom": band_top}


def _node_text(row: dict) -> str:
    return (
        f"{row['id']}  te {row['te']:.2f}\nES {row['es']:.2f}  EF {row['ef']:.2f}\n"
        f"LS {row['ls']:.2f}  LF {row['lf']:.2f}\nslack {row['slack']:.2f}"
    )


def _waypoints(spots: dict, level: dict, link: tuple[str, str], node: tuple[float, float]) -> list:
    """Where a link that skips levels passes each level whose box its straight line would cross:
    in the gap beside that level's boxes nearest to the line, so it never runs behind a box."""
    (_, y0), (_, y1) = spots[link[0]], spots[link[1]]
    first, last = level[link[0]], level[link[1]]
    points = []
    for lv in range(first + 1, last):
        column = [spots[k] for k in spots if level[k] == lv]
        guess = y0 + (y1 - y0) * (lv - first) / (last - first)
        if all(abs(y - guess) >= node[1] / 2 + GAP for _, y in column):
            continue
        sides = [y + side * (node[1] + GAP) / 2 for _, y in column for side in (-1, 1)]
        free = min(sides, key=lambda y: abs(y - guess))
        x = column[0][0]
        points += [(x - node[0] / 2 - GAP, free), (x + node[0] / 2 + GAP, free)]
    return points


def _draw_links(ax: plt.Axes, result: dict, layout: dict, node: tuple[float, float]) -> None:
    """Links within a band run beside the boxes they pass; a link into the second band runs down
    from its activity, along the gap between the bands and down the left edge to the activity."""
    on_path = set(zip(result["path"], result["path"][1:], strict=False))
    spots, level, split = layout["spots"], layout["level"], layout["split"]
    bus_x = MARGIN + BUS / 2
    for row in result["rows"]:
        for pred in row["preds"]:
            (x0, y0), (x1, y1) = spots[pred], spots[row["id"]]
            hot = (pred, row["id"]) in on_path
            style = {"color": CRITICAL if hot else DONE, "lw": 2 if hot else 0.8}
            zorder = 4 if hot else 1
            if level[pred] < split <= level[row["id"]]:
                gap = layout["gap"]
                points = [(x0, y0 + node[1] / 2), (x0, gap), (bus_x, gap), (bus_x, y1)]
            else:
                points = [
                    (x0 + node[0] / 2, y0),
                    *_waypoints(spots, level, (pred, row["id"]), node),
                ]
            if len(points) > 1:
                ax.plot(*zip(*points, strict=True), zorder=zorder, **style)
            ax.annotate(
                "",
                xy=(x1 - node[0] / 2, y1),
                xytext=points[-1],
                zorder=zorder,
                arrowprops={"arrowstyle": "->", "shrinkA": 0, **style},
            )


def _draw_nodes(ax: plt.Axes, result: dict, spots: dict, node: tuple[float, float]) -> None:
    for act_id, (x, y) in spots.items():
        row, on_path = result["rows_by_id"][act_id], act_id in result["path"]
        edge = CRITICAL if on_path or _critical(row) else INK
        corner = (x - node[0] / 2, y - node[1] / 2)
        _rect(ax, corner, node, facecolor=PAPER, edgecolor=edge, linewidth=2.2 if on_path else 1)
        ax.text(x, y, _node_text(row), color=INK, **CENTRED)


def network(result: dict, path: Path) -> None:
    """Activity-on-node network; critical activities and links drawn in red."""
    fig, ax = _page(LANDSCAPE_CM)
    page_w = LANDSCAPE_CM * PT_PER_CM
    title = _wrap(
        f"PERT network (activity on node, working days); critical path in red: "
        f"{' → '.join(result['path'])}",
        TITLE_PT,
        page_w - 2 * MARGIN,
    )
    ax.text(page_w / 2, MARGIN, title, ha="center", va="top", fontsize=TITLE_PT, parse_math=False)
    texts = [_node_text(r) for r in result["rows"]]
    widest = max(_text_width(line, TEXT_PT) for text in texts for line in text.split("\n"))
    node = (widest + 2 * PAD + BORDER_PT, max(_box_height(text) for text in texts))
    top = MARGIN + (title.count("\n") + 1) * LINE_EM * TITLE_PT + GAP
    layout = _network_layout(result["rows"], result["path"], node, top)
    _draw_links(ax, result, layout, node)
    _draw_nodes(ax, result, layout["spots"], node)
    key = _wrap(
        "Thick red: the critical path used for the variance. Thin red border: other activities "
        "with zero slack. Times in working days.",
        TEXT_PT,
        page_w - 2 * MARGIN,
    )
    key_top = layout["bottom"] - BAND_GAP + GAP
    ax.text(MARGIN, key_top, key, va="top", fontsize=TEXT_PT, color=INK)
    _fit_height(fig, ax, key_top + (key.count("\n") + 1) * LINE_EM * TEXT_PT)
    _save(fig, path)


def _wbs_box(
    ax: plt.Axes, corner: tuple[float, float], width: float, text: str, strong: bool
) -> float:
    """One WBS element, its text wrapped to the box; returns the box's height."""
    lines = _wrap(text, TEXT_PT, width - 2 * PAD - BORDER_PT)
    height = _box_height(lines)
    _rect(ax, corner, (width, height), facecolor=PLANNED if strong else PAPER, edgecolor=PLANNED)
    x, top = corner
    ax.text(x + width / 2, top + height / 2, lines, color=PAPER if strong else INK, **CENTRED)
    return height


def _wbs_column(
    ax: plt.Axes, result: dict, group: dict, corner: tuple[float, float], width: float
) -> float:
    """A level-1 element with its work packages listed under it; returns the bottom edge."""
    x, top = corner
    group_bottom = top + _wbs_box(ax, corner, width, f"{group['code']} {group['name']}", True)
    kids = sorted(
        (r for r in result["rows"] if r["wbs"].rsplit(".", 1)[0] == group["code"]),
        key=lambda r: [int(p) for p in r["wbs"].split(".")],
    )
    bottom, line_x = group_bottom, x + INDENT / 2
    for row in kids:
        kid_top = bottom + GAP / 2
        label = f"{row['wbs']} ({row['id']}) {row['name']}"
        height = _wbs_box(ax, (x + INDENT, kid_top), width - INDENT, label, False)
        ax.plot(
            [line_x, line_x, x + INDENT],
            [group_bottom, kid_top + height / 2, kid_top + height / 2],
            color=INK,
            lw=0.6,
        )
        bottom = kid_top + height
    return bottom


def _wbs_rows(
    ax: plt.Axes, result: dict, groups: list[dict], top: float, root_x: float
) -> tuple[list[float], float]:
    """The level-1 elements in rows of WBS_PER_ROW, each joined to a bar above it.

    Returns the height of each row's bar and the bottom edge of the last row."""
    pitch = (PORTRAIT_CM * PT_PER_CM - 2 * MARGIN - TRUNK) / WBS_PER_ROW
    rows = [groups[i : i + WBS_PER_ROW] for i in range(0, len(groups), WBS_PER_ROW)]
    bars, bottom = [], top
    for n, row in enumerate(rows):
        centers = [MARGIN + TRUNK + (k + 0.5) * pitch for k in range(len(row))]
        ends = [*centers, root_x] if n == 0 else centers
        left = MARGIN + TRUNK / 2 if len(rows) > 1 else min(ends)
        bar = top - LINK
        ax.plot([left, max(ends)], [bar, bar], color=INK, lw=0.8)
        for group, center in zip(row, centers, strict=True):
            ax.plot([center, center], [bar, top], color=INK, lw=0.8)
            corner = (center - pitch / 2 + GAP / 2, top)
            bottom = max(bottom, _wbs_column(ax, result, group, corner, pitch - GAP))
        bars.append(bar)
        top = bottom + 2 * LINK
    return bars, bottom


def wbs_tree(result: dict, path: Path) -> None:
    """The WBS as a tree: the project, its level-1 elements in rows of four, their work packages."""
    groups = [w for w in result["wbs"] if w["code"].count(".") == 1]
    root = next(w for w in result["wbs"] if "." not in w["code"])
    fig, ax = _page(PORTRAIT_CM)
    page_w = PORTRAIT_CM * PT_PER_CM
    title = "Work breakdown structure"
    ax.text(page_w / 2, MARGIN, title, ha="center", va="top", fontsize=TITLE_PT)
    root_w, root_top = page_w / 3, MARGIN + LINE_EM * TITLE_PT + GAP
    root_text = f"{root['code']} {root['name']}"
    root_bottom = root_top + _wbs_box(
        ax, ((page_w - root_w) / 2, root_top), root_w, root_text, True
    )
    bars, bottom = _wbs_rows(ax, result, groups, root_bottom + 2 * LINK, page_w / 2)
    if bars:  # a WBS of the root alone has no rows
        ax.plot([page_w / 2, page_w / 2], [root_bottom, bars[0]], color=INK, lw=0.8)
        ax.plot([MARGIN + TRUNK / 2] * 2, [bars[0], bars[-1]], color=INK, lw=0.8)
    _fit_height(fig, ax, bottom)
    _save(fig, path)
