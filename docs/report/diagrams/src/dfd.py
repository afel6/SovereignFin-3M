"""Data flow diagrams (report section 5.6): context, Level 0 and Level 1 of process 4.

Gane-Sarson notation, with the process numbers, store ids and actor names of
docs/report/sections/06-analysis-models.md and docs/report/model/catalogue.md. Writes
dfd-context, dfd-level0 and dfd-level1 (PNG and SVG) into the output folder.

Level 1 balances with Level 0: each flow that crosses the boundary of process 4 carries the
Level 0 name of a flow of process 4, or some of the items that name lists, and every Level 0
flow of process 4 appears on Level 1. Store flows stay unnamed on both levels.
"""

from pathlib import Path

from dfd_shapes import entity, legend, process, process_reference, store
from drawing import LINE, MUTED, arrow, canvas, save, text

SMALL_PT = 6.4
ANALYST = "Financial\nanalyst"
REVIEWER = "Risk\nreviewer"
OPERATOR = "System\noperator"
EVALUATOR = "Evaluator"
LLM = "LLM\nprovider"
HUB = "Hugging Face\nHub"
REFERENCE_KEY = (
    "Dashed box: process 6 of Level 0,\n"
    "drawn where it exchanges data\n"
    "with process 4. Symbols as on\n"
    "the context and Level 0 diagrams."
)


def _line(ax, points) -> None:
    """A flow segment without an arrowhead (a shared trunk)."""
    ax.plot([p[0] for p in points], [p[1] for p in points], color=LINE, lw=0.9, zorder=3)


def _label(ax, x: float, y: float, content: str, ha: str = "center") -> None:
    text(ax, x, y, content, size=SMALL_PT, ha=ha)


def context(out_dir: Path) -> None:
    fig, ax = canvas(7.6, 5.6, "Data flow diagram: context")
    process(ax, 2.7, 0.95, 2.2, 2.75, "0", "SovereignFin-3M")
    entity(ax, 0.25, 3.05, 1.3, 0.6, ANALYST)
    entity(ax, 0.25, 1.3, 1.3, 0.6, REVIEWER)
    entity(ax, 2.3, 4.55, 1.35, 0.55, OPERATOR)
    entity(ax, 6.0, 4.0, 1.35, 0.5, EVALUATOR)
    entity(ax, 6.0, 2.35, 1.35, 0.6, HUB)
    entity(ax, 6.0, 0.95, 1.35, 0.6, LLM)
    arrow(ax, [(1.55, 3.5), (2.7, 3.5)])
    _label(ax, 2.12, 3.9, "question, thread id,\ncompany chosen")
    arrow(ax, [(2.7, 3.2), (1.55, 3.2)])
    _label(ax, 2.12, 2.75, "answer with citations\nand chart, step events,\ndashboard views")
    arrow(ax, [(1.55, 1.75), (2.7, 1.75)])
    _label(ax, 2.12, 2.0, "company chosen")
    arrow(ax, [(2.7, 1.45), (1.55, 1.45)])
    _label(ax, 2.12, 1.1, "red flags,\ncompany detail")
    arrow(ax, [(3.0, 4.55), (3.0, 3.7)])
    _label(ax, 2.95, 4.12, "build commands,\nconfiguration", ha="right")
    arrow(ax, [(3.35, 3.7), (3.35, 4.55)])
    _label(ax, 3.42, 4.12, "health status,\nevaluation reports", ha="left")
    arrow(ax, [(6.0, 4.35), (4.9, 3.6)])
    _label(ax, 5.75, 4.62, "verify.py run")
    arrow(ax, [(4.9, 3.3), (6.0, 4.05)])
    _label(ax, 5.62, 3.42, "PASS or FAIL per claim,\nrecorded answers")
    arrow(ax, [(6.0, 2.8), (4.9, 2.8)])
    _label(ax, 5.45, 3.0, "10-K Q/A file,\nembedding models")
    arrow(ax, [(4.9, 2.5), (6.0, 2.5)])
    _label(ax, 5.45, 2.3, "download requests")
    arrow(ax, [(4.9, 1.4), (6.0, 1.4)])
    _label(ax, 5.45, 1.72, "question, selected\nevidence, prompts")
    arrow(ax, [(6.0, 1.1), (4.9, 1.1)])
    _label(ax, 5.45, 0.88, "plan, draft answer")
    legend(ax, 0.25, 0.08)
    save(fig, out_dir, "dfd-context")


def _level0_build(ax) -> None:
    """Processes 1 to 3 with their sources above and the stores they write below."""
    entity(ax, 5.6, 8.55, 1.4, 0.5, OPERATOR)
    entity(ax, 1.95, 8.15, 0.95, 0.5, HUB)
    process(ax, 0.45, 6.9, 1.4, 0.9, "1", "Prepare data")
    process(ax, 2.85, 6.9, 1.5, 0.9, "2", "Build indexes")
    process(ax, 5.3, 6.9, 1.4, 0.9, "3", "Score\ntransactions")
    _line(ax, [(5.6, 8.85), (0.7, 8.85), (0.7, 8.6)])
    arrow(ax, [(0.7, 8.6), (0.7, 7.8)])
    arrow(ax, [(4.0, 8.85), (4.0, 7.8)])
    arrow(ax, [(6.0, 8.55), (6.0, 7.8)])
    _label(ax, 2.6, 8.98, "build commands, configuration")
    arrow(ax, [(2.05, 8.15), (1.65, 7.8)])
    arrow(ax, [(1.4, 7.8), (1.95, 8.3)])
    _label(ax, 1.15, 8.25, "10-K Q/A file")
    arrow(ax, [(2.8, 8.15), (3.15, 7.8)])
    arrow(ax, [(3.35, 7.8), (2.9, 8.35)])
    _label(ax, 3.4, 8.18, "embedding\nmodels", ha="left")
    _label(ax, 2.42, 7.97, "download\nrequests")
    store(ax, 0.2, 5.5, 0.95, 0.4, "D2", "ERP data")
    store(ax, 1.45, 5.5, 1.0, 0.4, "D1", "Cleaned\n10-K file")
    store(ax, 2.7, 5.5, 0.95, 0.4, "D3", "Passage\nindex")
    store(ax, 3.85, 5.5, 0.95, 0.4, "D4", "KG files")
    store(ax, 5.0, 5.5, 0.95, 0.4, "D2", "ERP data", duplicate=True)
    store(ax, 6.25, 5.5, 1.05, 0.4, "D5", "Anomaly\nscores")
    arrow(ax, [(0.75, 6.9), (0.6, 5.9)])
    arrow(ax, [(1.6, 6.9), (1.75, 5.9)])
    arrow(ax, [(2.3, 5.9), (2.95, 6.9)])
    arrow(ax, [(3.15, 6.9), (3.15, 5.9)])
    arrow(ax, [(4.2, 6.9), (4.3, 5.9)])
    arrow(ax, [(5.1, 5.9), (4.35, 7.1)])
    arrow(ax, [(5.8, 5.9), (5.6, 6.9)])
    arrow(ax, [(6.45, 6.9), (6.65, 5.9)])


def _level0_answer(ax) -> None:
    """Process 4 with its reads, the LLM provider and the analyst."""
    process(ax, 1.3, 3.3, 2.1, 1.4, "4", "Answer questions")
    entity(ax, 0.15, 4.15, 0.9, 0.5, ANALYST)
    entity(ax, 0.15, 3.3, 0.9, 0.5, LLM)
    store(ax, 1.4, 2.5, 0.95, 0.4, "D5", "Anomaly\nscores", duplicate=True)
    store(ax, 2.5, 2.5, 1.05, 0.4, "D6", "Thread\ncheckpoints")
    arrow(ax, [(0.7, 5.5), (1.45, 4.7)])
    arrow(ax, [(3.15, 5.5), (3.15, 4.7)])
    arrow(ax, [(4.0, 5.5), (3.4, 4.65)])
    arrow(ax, [(1.05, 4.55), (1.3, 4.55)])
    arrow(ax, [(1.3, 4.25), (1.05, 4.25)])
    _label(ax, 0.6, 4.85, "question,\nthread id")
    _label(ax, 0.62, 3.98, "answer, step events")
    arrow(ax, [(1.3, 3.7), (1.05, 3.7)])
    arrow(ax, [(1.05, 3.4), (1.3, 3.4)])
    _label(ax, 0.6, 3.0, "question, evidence,\nprompts; plan, draft")
    arrow(ax, [(1.85, 2.9), (1.85, 3.3)])
    arrow(ax, [(2.75, 3.3), (2.75, 2.9)])
    arrow(ax, [(3.2, 2.9), (3.2, 3.3)])
    arrow(ax, [(2.42, 3.3), (2.42, 1.8)])


def _level0_dashboard(ax) -> None:
    """Processes 5 and 6 with their stores and people, and the benchmark flows with 4."""
    process(ax, 4.95, 3.85, 1.5, 0.8, "5", "Serve dashboard")
    process(ax, 4.95, 1.4, 1.5, 0.9, "6", "Verify and\nevaluate")
    store(ax, 4.95, 2.75, 1.05, 0.4, "D7", "Evaluation\nresults")
    entity(ax, 6.75, 4.3, 0.8, 0.45, REVIEWER)
    entity(ax, 6.75, 3.45, 0.8, 0.45, ANALYST, duplicate=True)
    entity(ax, 6.75, 1.65, 0.8, 0.45, EVALUATOR)
    entity(ax, 1.5, 1.3, 1.1, 0.5, OPERATOR, duplicate=True)
    arrow(ax, [(4.6, 5.5), (5.05, 4.65)])
    arrow(ax, [(5.3, 5.5), (5.3, 4.65)])
    arrow(ax, [(6.45, 5.5), (6.3, 4.65)])
    arrow(ax, [(5.45, 3.15), (5.45, 3.85)])
    arrow(ax, [(5.75, 2.3), (5.75, 2.75)])
    arrow(ax, [(5.2, 2.75), (5.2, 2.3)])
    arrow(ax, [(6.75, 4.6), (6.45, 4.6)])
    arrow(ax, [(6.45, 4.4), (6.75, 4.4)])
    _label(ax, 7.15, 5.05, "company chosen;\nred flags,\ncompany detail")
    arrow(ax, [(6.75, 3.8), (6.45, 4.0)])
    arrow(ax, [(6.45, 3.9), (6.75, 3.6)])
    _label(ax, 7.15, 3.15, "company chosen;\ndashboard views")
    arrow(ax, [(6.75, 2.0), (6.45, 2.0)])
    arrow(ax, [(6.45, 1.75), (6.75, 1.75)])
    _label(ax, 7.12, 2.4, "verify.py run")
    _label(ax, 7.12, 1.25, "PASS or FAIL,\nrecorded answers")
    arrow(ax, [(3.4, 4.1), (3.9, 4.1), (3.9, 2.1), (4.95, 2.1)])
    arrow(ax, [(4.95, 1.85), (3.7, 1.85), (3.7, 3.9), (3.4, 3.9)])
    _label(ax, 4.45, 2.25, "answers")
    _label(ax, 4.42, 1.7, "benchmark\nquestions")
    arrow(ax, [(4.95, 1.55), (2.6, 1.55)])
    _label(ax, 3.3, 1.38, "evaluation reports")
    _label(ax, 2.05, 2.15, "health status", ha="center")


def level0(out_dir: Path) -> None:
    fig, ax = canvas(7.6, 9.55, "Data flow diagram: Level 0")
    _level0_build(ax)
    _level0_answer(ax)
    _level0_dashboard(ax)
    legend(ax, 2.9, 0.1)
    save(fig, out_dir, "dfd-level0")


def _level1_top(ax) -> None:
    entity(ax, 1.75, 7.95, 1.3, 0.5, ANALYST)
    entity(ax, 0.15, 7.95, 1.1, 0.5, OPERATOR, duplicate=True)
    process_reference(ax, 3.6, 7.95, 1.4, 0.5, "6 Verify and\nevaluate")
    store(ax, 0.25, 6.95, 1.05, 0.4, "D6", "Thread\ncheckpoints")
    process(ax, 1.75, 6.6, 1.5, 0.9, "4.1", "Check and screen\nthe request")
    process(ax, 3.75, 6.6, 1.5, 0.9, "4.2", "Plan and route")
    entity(ax, 5.9, 6.75, 1.3, 0.6, LLM)
    arrow(ax, [(2.2, 7.95), (2.2, 7.5)])
    _label(ax, 2.15, 7.72, "question,\nthread id", ha="right")
    arrow(ax, [(2.75, 7.5), (2.75, 7.95)])
    _label(ax, 2.82, 7.72, "answer", ha="left")
    arrow(ax, [(1.75, 7.4), (0.7, 7.95)])
    _label(ax, 0.55, 7.55, "health status")
    arrow(ax, [(3.75, 7.95), (3.75, 7.62), (3.25, 7.62), (3.25, 7.4)])
    _label(ax, 4.3, 7.75, "benchmark\nquestions", ha="left")
    arrow(ax, [(1.3, 7.15), (1.75, 7.15)])
    arrow(ax, [(3.25, 7.05), (3.75, 7.05)])
    _label(ax, 3.5, 6.85, "accepted\nquestion")
    arrow(ax, [(5.25, 7.25), (5.9, 7.25)])
    _label(ax, 5.57, 7.5, "question,\nprompts")
    arrow(ax, [(5.9, 6.9), (5.25, 6.9)])
    _label(ax, 5.57, 6.7, "plan")


TOOLS = (
    (0.45, "4.3", "Search\npassages", "D3", "Passage\nindex"),
    (2.15, "4.4", "Run named\nquery", "D2", "ERP data"),
    (3.85, "4.5", "Read anomaly\nscores", "D5", "Anomaly\nscores"),
    (5.55, "4.6", "Look up\nfacts", "D4", "KG files"),
)
TOOL_W, TOOL_Y, TOOL_H, GAP_W = 1.25, 4.85, 0.9, 0.45
STORE_Y, EVIDENCE_Y, CALLS_Y = 3.95, 3.55, 6.2


def _level1_tools(ax) -> None:
    _line(ax, [(4.5, 6.6), (4.5, CALLS_Y)])
    _line(ax, [(TOOLS[0][0] + TOOL_W / 2, CALLS_Y), (TOOLS[-1][0] + TOOL_W / 2, CALLS_Y)])
    _label(ax, 3.0, CALLS_Y + 0.13, "tools to run with their parameters")
    for x, pid, name, sid, store_name in TOOLS:
        mid, right = x + TOOL_W / 2, x + TOOL_W
        arrow(ax, [(mid, CALLS_Y), (mid, TOOL_Y + TOOL_H)])
        process(ax, x, TOOL_Y, TOOL_W, TOOL_H, pid, name)
        store(ax, x + 0.05, STORE_Y, 1.1, 0.4, sid, store_name)
        arrow(ax, [(mid, STORE_Y + 0.4), (mid, TOOL_Y)])
        gap_x = right + GAP_W / 2
        _line(ax, [(right, TOOL_Y + 0.25), (gap_x, TOOL_Y + 0.25), (gap_x, EVIDENCE_Y)])
    first_gap = TOOLS[0][0] + TOOL_W + GAP_W / 2
    last_gap = TOOLS[-1][0] + TOOL_W + GAP_W / 2
    _line(ax, [(first_gap, EVIDENCE_Y), (last_gap, EVIDENCE_Y)])
    arrow(ax, [(4.47, EVIDENCE_Y), (4.47, 3.35)])
    _label(ax, 2.5, EVIDENCE_Y - 0.2, "evidence,\nrows")


def _level1_bottom(ax) -> None:
    process(ax, 3.5, 2.55, 1.95, 0.8, "4.7", "Write answer")
    entity(ax, 6.1, 2.65, 1.2, 0.55, LLM, duplicate=True)
    process(ax, 3.5, 1.35, 1.95, 0.8, "4.8", "Check answer")
    process(ax, 3.5, 0.15, 1.95, 0.8, "4.9", "Build chart\nand reply")
    entity(ax, 6.1, 0.15, 1.2, 0.5, ANALYST, duplicate=True)
    store(ax, 6.1, 1.3, 1.1, 0.4, "D6", "Thread\ncheckpoints", duplicate=True)
    arrow(ax, [(5.45, 3.1), (6.1, 3.1)])
    _label(ax, 5.47, 3.3, "question, evidence, prompts", ha="left")
    arrow(ax, [(6.1, 2.8), (5.45, 2.8)])
    _label(ax, 5.77, 2.6, "draft")
    arrow(ax, [(4.47, 2.55), (4.47, 2.15)])
    _label(ax, 5.25, 2.35, "draft, labelled evidence", ha="left")
    arrow(ax, [(4.47, 1.35), (4.47, 0.95)])
    _label(ax, 4.55, 1.15, "checked answer with citations,\nor not_found or refused", ha="left")
    arrow(ax, [(5.45, 0.4), (6.1, 0.4)])
    _label(ax, 5.77, 0.64, "answer,\nstep events")
    arrow(ax, [(5.45, 0.95), (6.1, 1.5)])
    rows_x = TOOLS[1][0] + TOOL_W / 2 + 0.3
    arrow(ax, [(rows_x, EVIDENCE_Y), (rows_x, 1.15), (3.65, 1.15), (3.65, 0.95)])
    _label(ax, rows_x - 0.05, 1.6, "rows from\n4.4 and 4.5", ha="right")
    exit_path = [(1.75, 6.75), (0.1, 6.75), (0.1, 0.28), (3.5, 0.28)]
    arrow(ax, exit_path)
    _line(ax, [(3.95, 6.6), (3.95, 6.42), (0.1, 6.42)])
    _label(ax, 1.3, 1.3, "refusal, or an early outcome\n(refused, clarify, not_found)")
    process_reference(ax, 1.0, 0.42, 1.35, 0.46, "6 Verify and\nevaluate")
    text(ax, 0.3, 2.45, REFERENCE_KEY, size=6.2, ha="left", color=MUTED)
    arrow(ax, [(3.5, 0.65), (2.35, 0.65)])
    _label(ax, 2.92, 0.82, "answers")


def level1(out_dir: Path) -> None:
    fig, ax = canvas(7.6, 9.1, "Data flow diagram: Level 1 of process 4, Answer questions")
    _level1_top(ax)
    _level1_tools(ax)
    _level1_bottom(ax)
    save(fig, out_dir, "dfd-level1")


def draw(out_dir: Path) -> None:
    context(out_dir)
    level0(out_dir)
    level1(out_dir)
