"""The charts at their printed size: text size, page fit, text in its box, links beside boxes."""

import contextlib
import copy

import matplotlib.pyplot as plt
import numpy as np
import pytest
from matplotlib.patches import FancyBboxPatch
from matplotlib.text import Annotation, Text
from PIL import Image

from docs.report.calc import build, charts, pert
from docs.report.calc.tests.conftest import INPUTS

DRAW = {"gantt.png": charts.gantt, "pert.png": charts.network, "wbs.png": charts.wbs_tree}
PRINT_CM = {"gantt.png": 16.0, "wbs.png": 16.0, "pert.png": 24.0}
MAX_HEIGHT_CM = {"gantt.png": 23.6, "wbs.png": 23.6, "pert.png": 17.2}
MIN_PRINTED_PT = 7.0
BOXED = ("pert.png", "wbs.png")
EDGE_PX = 0.5
SLIVER = 0.02


@pytest.fixture(scope="module")
def schedule():
    return build.compute(build._load(INPUTS))["schedule"]


@contextlib.contextmanager
def _drawn(result: dict):
    """Each chart of result drawn as its PNG is saved, by file name; closed on leaving."""
    found = {}

    def keep(fig, path):
        fig.set_dpi(charts.DPI)  # as the PNG is saved
        fig.canvas.draw()
        found[path] = fig

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(charts, "_save", keep)
            for name, draw in DRAW.items():
                draw(result, name)
        yield found
    finally:
        for fig in found.values():
            plt.close(fig)


@pytest.fixture(scope="module")
def figures(schedule):
    with _drawn(schedule) as found:
        yield found


def _drawn_texts(fig) -> list[Text]:
    """Every text the image shows: tick labels of an axes drawn without axis lines are left out."""
    hidden = [
        t for ax in fig.axes if not ax.axison for t in ax.get_xticklabels() + ax.get_yticklabels()
    ]
    return [
        t
        for t in fig.findobj(Text)
        if t.get_visible() and t.get_text().strip() and not any(t is h for h in hidden)
    ]


def _bare(text: str) -> str:
    return "".join(text.split())


def _size_cm(fig) -> tuple[float, float]:
    width, height = fig.get_size_inches()
    return width * 2.54, height * 2.54


@pytest.mark.parametrize("name", DRAW)
def test_smallest_text_prints_at_seven_points_or_more(figures, name):
    """A WBS drawn 19 inches wide with 7.5 pt text prints at 2.5 pt on 16 cm and fails here."""
    width_cm, _ = _size_cm(figures[name])
    assert width_cm == pytest.approx(PRINT_CM[name], abs=0.01)
    smallest = min(t.get_fontsize() for t in _drawn_texts(figures[name]))
    assert smallest * PRINT_CM[name] / width_cm >= MIN_PRINTED_PT


@pytest.mark.parametrize("name", DRAW)
def test_chart_fits_the_report_page_at_its_width(figures, name):
    """A chart taller than the page is scaled down by the report and its text shrinks."""
    _, height_cm = _size_cm(figures[name])
    assert height_cm <= MAX_HEIGHT_CM[name]


def test_png_is_as_wide_as_its_print_width_at_the_chart_resolution(schedule, tmp_path):
    """A PNG saved at another resolution than the one the widths are drawn for fails here."""
    for name, draw in DRAW.items():
        draw(schedule, tmp_path / name)
        with Image.open(tmp_path / name) as image:
            width_px = image.width
        assert width_px == pytest.approx(PRINT_CM[name] / 2.54 * charts.DPI, abs=2)


def _inside(inner, outer) -> bool:
    return (
        inner.x0 >= outer.x0 - EDGE_PX
        and inner.y0 >= outer.y0 - EDGE_PX
        and inner.x1 <= outer.x1 + EDGE_PX
        and inner.y1 <= outer.y1 + EDGE_PX
    )


@pytest.mark.parametrize("name", DRAW)
def test_every_text_stays_inside_the_figure(figures, name):
    """A label cut at the figure edge (a long Gantt label, a wide title) fails here."""
    fig = figures[name]
    renderer = fig.canvas.get_renderer()
    for text in _drawn_texts(fig):
        assert _inside(text.get_window_extent(renderer), fig.bbox), text.get_text()


@pytest.mark.parametrize("name", BOXED)
def test_text_in_a_box_stays_inside_the_box(figures, schedule, name):
    """Bigger text in boxes sized for the old smaller text spills over the box edge and fails."""
    fig = figures[name]
    renderer = fig.canvas.get_renderer()
    boxes = [
        p.get_window_extent(renderer) for p in fig.axes[0].patches if isinstance(p, FancyBboxPatch)
    ]
    boxed = 0
    for text in _drawn_texts(fig):
        extent = text.get_window_extent(renderer)
        centre = ((extent.x0 + extent.x1) / 2, (extent.y0 + extent.y1) / 2)
        for box in (b for b in boxes if b.contains(*centre)):
            boxed += 1
            assert _inside(extent, box), text.get_text()
    assert boxed >= len(schedule["rows"])


def test_wbs_wrapping_keeps_every_word_of_every_label(figures, schedule):
    """A wrap that drops or cuts words (or shortens a label) fails here."""
    drawn = {_bare(t.get_text()) for t in _drawn_texts(figures["wbs.png"])}
    groups = {w["code"] for w in schedule["wbs"] if w["code"].count(".") == 1}
    for element in (w for w in schedule["wbs"] if w["code"].count(".") <= 1):
        assert _bare(f"{element['code']} {element['name']}") in drawn
    for row in (r for r in schedule["rows"] if r["wbs"].rsplit(".", 1)[0] in groups):
        assert _bare(f"{row['wbs']} ({row['id']}) {row['name']}") in drawn


def test_pert_node_shows_every_value_of_its_activity(figures, schedule):
    """A node that loses a value or rounds it differently fails here."""
    drawn = {_bare(t.get_text()) for t in _drawn_texts(figures["pert.png"])}
    for r in schedule["rows"]:
        values = (r["te"], r["es"], r["ef"], r["ls"], r["lf"], r["slack"])
        te, es, ef, ls, lf, slack = (f"{v:.2f}" for v in values)
        assert f"{r['id']}te{te}ES{es}EF{ef}LS{ls}LF{lf}slack{slack}" in drawn


def _segments(ax) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    out = []
    for line in ax.lines:
        xs, ys = line.get_data()
        out += list(
            zip(zip(xs[:-1], ys[:-1], strict=True), zip(xs[1:], ys[1:], strict=True), strict=True)
        )
    arrows = [a for a in ax.texts if isinstance(a, Annotation)]
    return out + [(a.xyann, a.xy) for a in arrows]


def _shrunk(patch) -> tuple[float, float, float, float]:
    """A box less a sliver along each edge, so a link that ends on the edge is not inside it."""
    x, y, w, h = patch.get_x(), patch.get_y(), patch.get_width(), patch.get_height()
    return x + SLIVER * w, y + SLIVER * h, x + (1 - SLIVER) * w, y + (1 - SLIVER) * h


def test_pert_links_never_run_behind_or_across_a_box(figures, schedule):
    """A straight link from K to P drawn behind O's box reads as K to O and fails here."""
    ax = figures["pert.png"].axes[0]
    boxes = [_shrunk(p) for p in ax.patches if isinstance(p, FancyBboxPatch)]
    assert len(boxes) == len(schedule["rows"])
    arrows = [a for a in ax.texts if isinstance(a, Annotation)]
    assert len(arrows) == sum(len(r["preds"]) for r in schedule["rows"])
    share = np.linspace(0, 1, 400)
    for (x0, y0), (x1, y1) in _segments(ax):
        xs, ys = x0 + (x1 - x0) * share, y0 + (y1 - y0) * share
        for left, top, right, bottom in boxes:
            inside = (xs > left) & (xs < right) & (ys > top) & (ys < bottom)
            assert not inside.any(), ((x0, y0), (x1, y1))


def _node_centres(ax) -> dict[str, tuple[float, float]]:
    """Each PERT node's box centre in points, y growing down the page, by its activity id."""
    boxes = [p.get_bbox() for p in ax.patches if isinstance(p, FancyBboxPatch)]
    texts = [t for t in ax.texts if not isinstance(t, Annotation)]
    return {
        t.get_text().split()[0]: ((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2)
        for t in texts
        for b in boxes
        if b.contains(*t.get_position())
    }


def test_pert_critical_path_sits_on_each_band_middle_row(figures, schedule):
    """A layout that stacks each level in id order, moving the path off the middle, fails here."""
    centres = _node_centres(figures["pert.png"].axes[0])
    assert set(centres) == {r["id"] for r in schedule["rows"]}
    level = charts._levels(schedule["rows"])
    split = charts._split(schedule["rows"], level)
    path = schedule["path"]
    for band in (range(split), range(split, max(level.values()) + 1)):
        rows_y = {centres[i][1] for i in path if level[i] in band}
        assert len(rows_y) == 1, band
        (middle,) = rows_y
        for lv in band:
            others = [centres[i][1] for i in centres if level[i] == lv and i not in path]
            above = sum(y < middle for y in others)
            below = sum(y > middle for y in others)
            assert (above, below) == (len(others) // 2, len(others) - len(others) // 2), lv


def test_wbs_of_the_root_alone_still_draws(schedule, tmp_path):
    """A tree that assumes at least one level-1 element crashes on this valid WBS."""
    root_only = {**schedule, "wbs": [w for w in schedule["wbs"] if "." not in w["code"]]}
    charts.wbs_tree(root_only, tmp_path / "wbs.png")
    assert (tmp_path / "wbs.png").stat().st_size > 0


def test_network_longer_than_two_bands_still_draws(tmp_path):
    """A band split with no level left to choose from crashes on a network of 17 levels."""
    data = copy.deepcopy(build._load(INPUTS)["schedule.json"])
    last = data["activities"][-1]
    extra = [
        {
            **last,
            "id": f"V{n}",
            "wbs": f"{last['wbs']}{n}",
            "preds": [f"V{n - 1}" if n else last["id"]],
        }
        for n in range(5)
    ]
    data["activities"] = [*data["activities"], *extra]
    result = pert.analyse(data)
    charts.network(result, tmp_path / "pert.png")
    assert (tmp_path / "pert.png").stat().st_size > 0


def test_names_with_dollar_signs_are_drawn_as_plain_text():
    """A name read as a formula crashes the build on "$}$" (no valid formula) and fails here."""
    name = "Budget $}$ check"
    data = copy.deepcopy(build._load(INPUTS)["schedule.json"])
    data["activities"][0]["name"] = name
    data["wbs"][1]["name"] = name
    with _drawn(pert.analyse(data)) as found:
        for chart in ("gantt.png", "wbs.png"):
            drawn = [_bare(t.get_text()) for t in _drawn_texts(found[chart])]
            assert any(_bare(name) in text for text in drawn), chart


def test_network_of_few_levels_is_drawn_in_one_band(schedule, tmp_path):
    """A second band made for a network that fits one row of levels would leave a band empty."""
    data = copy.deepcopy(build._load(INPUTS)["schedule.json"])
    first_band = {"A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "M1"}
    data["activities"] = [a for a in data["activities"] if a["id"] in first_band]
    charts.network(pert.analyse(data), tmp_path / "short.png")
    charts.network(schedule, tmp_path / "full.png")
    with Image.open(tmp_path / "short.png") as short, Image.open(tmp_path / "full.png") as full:
        assert short.width == full.width
        assert short.height < full.height * 0.7
