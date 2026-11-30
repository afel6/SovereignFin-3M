"""Charts for the core benchmark: accuracy, latency and outcome mix per arm and kind."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evaluation.core.report import TARGET_P95_S, GroupSummary, Scored

ACCURACY_PNG = "accuracy.png"
LATENCY_PNG = "latency.png"
OUTCOMES_PNG = "outcomes.png"
ARM_COLORS = {
    "system": "#2a78d6",
    "baseline": "#eb6834",
    "system_guard_off": "#1baf7a",
    "system_dense": "#eda100",
}
FALLBACK_COLOR = "#52514e"
LATENCY_KINDS = ("tenk", "two_source", "sql", "anomaly", "heldout_sql", "heldout_anomaly")
OUTCOME_COLORS = {
    "answered": "#2a78d6",
    "not_found": "#eb6834",
    "refused": "#1baf7a",
    "clarify": "#eda100",
    "error": "#e34948",
}
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
SURFACE = "#fcfcfb"
GRID = "#e4e3df"
DPI = 130
FIGSIZE = (9.0, 5.0)
BAR_GAP = 0.04
GROUP_WIDTH = 0.8
ACCURACY_HEADROOM = 1.1
BAR_WIDTH = 0.6
LEGEND_OFFSET_Y = -0.15
MS_PER_S = 1000.0
ACCURACY_METRICS = (
    ("numeric_match_rate", "numeric match"),
    ("citation_correct_rate", "citation correct"),
    ("wrong_rate_numeric", "answered wrong"),
    ("not_found_rate", "not found"),
    ("f1_all", "token F1"),
)


def _plt() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot

    return pyplot


def _style(ax: Any) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK_SECONDARY)
    ax.tick_params(colors=INK_SECONDARY)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _new_figure(title: str) -> tuple[Any, Any]:
    fig, ax = _plt().subplots(figsize=FIGSIZE, facecolor=SURFACE)
    _style(ax)
    ax.set_title(title, color=INK, loc="left", fontsize=12)
    return fig, ax


def _save(fig: Any, path: Path) -> Path:
    fig.savefig(path, dpi=DPI, facecolor=SURFACE, bbox_inches="tight")
    _plt().close(fig)
    return path


def _value_label(ax: Any, x: float, height: float, text: str) -> None:
    ax.text(x, height, text, ha="center", va="bottom", fontsize=8, color=INK_SECONDARY)


def _accuracy(summaries: Sequence[GroupSummary], out_dir: Path) -> Path:
    fig, ax = _new_figure("Core benchmark on 10-K questions, per arm")
    tenk = {s.arm: s for s in summaries if s.kind == "tenk"}
    arms = [arm for arm in ARM_COLORS if arm in tenk]
    width = GROUP_WIDTH / max(len(arms), 1)
    for a, arm in enumerate(arms):
        xs, heights, labels = [], [], []
        for m, (attr, _) in enumerate(ACCURACY_METRICS):
            value = getattr(tenk[arm], attr)
            xs.append(m - GROUP_WIDTH / 2 + width * (a + 0.5))
            heights.append(0.0 if math.isnan(value) else value)
            labels.append("n/a" if math.isnan(value) else f"{value:.3f}")
        ax.bar(xs, heights, width - BAR_GAP, color=ARM_COLORS.get(arm, FALLBACK_COLOR), label=arm)
        for x, h, text in zip(xs, heights, labels, strict=True):
            _value_label(ax, x, h, text)
    ax.set_xticks(range(len(ACCURACY_METRICS)), [label for _, label in ACCURACY_METRICS])
    ax.set_ylim(0, ACCURACY_HEADROOM)
    ax.set_ylabel("rate", color=INK_SECONDARY)
    if arms:
        ax.legend(frameon=False, labelcolor=INK)
    return _save(fig, out_dir / ACCURACY_PNG)


def _latency(scored: Sequence[Scored], out_dir: Path) -> Path:
    fig, ax = _new_figure("Latency per ask (seconds, harness pacing excluded)")
    groups = [
        (kind, arm, [s.latency_ms / MS_PER_S for s in scored if s.kind == kind and s.arm == arm])
        for kind in LATENCY_KINDS
        for arm in ARM_COLORS
    ]
    groups = [g for g in groups if g[2]]
    if groups:
        box = ax.boxplot(
            [g[2] for g in groups], patch_artist=True, medianprops={"color": INK}, widths=BAR_WIDTH
        )
        for patch, (_, arm, _) in zip(box["boxes"], groups, strict=True):
            patch.set_facecolor(ARM_COLORS.get(arm, FALLBACK_COLOR))
            patch.set_edgecolor(SURFACE)
        ax.set_xticks(range(1, len(groups) + 1), [f"{k}\n{a}" for k, a, _ in groups])
    ax.axhline(TARGET_P95_S, color=INK_SECONDARY, linestyle="--", linewidth=1)
    ax.text(
        0.01,
        TARGET_P95_S,
        f"p95 target {TARGET_P95_S:.0f} s",
        color=INK_SECONDARY,
        transform=ax.get_yaxis_transform(),
        va="bottom",
        fontsize=8,
    )
    ax.set_ylabel("seconds", color=INK_SECONDARY)
    return _save(fig, out_dir / LATENCY_PNG)


def _outcomes(summaries: Sequence[GroupSummary], out_dir: Path) -> Path:
    fig, ax = _new_figure("Outcome mix per kind and arm")
    names = [f"{s.kind}\n{s.arm}" for s in summaries]
    bottoms = [0.0] * len(summaries)
    for outcome, color in OUTCOME_COLORS.items():
        shares = [getattr(s, outcome) / s.n if s.n else 0.0 for s in summaries]
        ax.bar(
            names,
            shares,
            BAR_WIDTH,
            bottom=bottoms,
            color=color,
            edgecolor=SURFACE,
            linewidth=2,
            label=outcome,
        )
        bottoms = [b + v for b, v in zip(bottoms, shares, strict=True)]
    ax.set_ylim(0, 1)
    ax.set_ylabel("share of asks", color=INK_SECONDARY)
    ax.legend(
        frameon=False,
        labelcolor=INK,
        ncols=len(OUTCOME_COLORS),
        loc="upper center",
        bbox_to_anchor=(0.5, LEGEND_OFFSET_Y),
    )
    return _save(fig, out_dir / OUTCOMES_PNG)


def draw(summaries: Sequence[GroupSummary], scored: Sequence[Scored], out_dir: Path) -> list[Path]:
    """Draw accuracy.png, latency.png and outcomes.png into out_dir and return their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return [
        _accuracy(summaries, out_dir),
        _latency(scored, out_dir),
        _outcomes(summaries, out_dir),
    ]
