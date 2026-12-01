"""Layered architecture diagram (report section 5.8): out/architecture.png and .svg."""

from pathlib import Path

from drawing import MUTED, arrow, box, canvas, rect, save, text

WIDTH, HEIGHT = 7.0, 8.9
LEFT, BAND_W = 0.34, 5.25  # bands inside the machine boundary
COLUMNS = 5
COL_W = BAND_W / COLUMNS
GAP = 0.06  # space between boxes in a band
BAND_H = 1.12
BAND_TITLE_H = 0.24
BOX_PT, DETAIL_GAP = 7.6, 0.08
SIDE_X, SIDE_W = 5.86, 1.05  # the column outside the machine
# Band name -> (lower y, fill); the bands run top to bottom.
BANDS = {
    "Presentation": (6.95, "#F1F5F9"),
    "API: FastAPI on 127.0.0.1:8000 (orchestrator)": (5.45, "#EEF2FF"),
    "Orchestration: LangGraph supervisor (orchestrator)": (3.95, "#F0FDF4"),
    "Engines": (2.45, "#FFF7ED"),
    "Data on this machine": (0.95, "#FEF2F2"),
}
PRESENTATION, API, ORCHESTRATION, ENGINES, DATA = (y for y, _ in BANDS.values())
OFFLINE_BUILD = (
    "Offline build (CLIs): data_pipeline (download, clean, synth) -> database.rebuild\n"
    "-> rdl_engine.train -> rag_engine build-index -> atlas_kv build"
)


def col(start: float, span: float = 1.0) -> tuple[float, float]:
    """x and width of a box over `span` columns from column `start` (fractions allowed)."""
    return LEFT + start * COL_W + GAP, span * COL_W - 2 * GAP


def band_box(band_y: float, start: float, span: float, title: str, detail: str) -> tuple:
    x, w = col(start, span)
    y, h = band_y + DETAIL_GAP, BAND_H - BAND_TITLE_H - 2 * DETAIL_GAP
    return x, y, w, h, title, detail


BOXES = [
    band_box(
        PRESENTATION,
        0,
        2,
        "App page  (frontend/web)",
        "React page: Red flags, Data, Agent,\nKnowledge graph and Evidence tabs",
    ),
    band_box(PRESENTATION, 2, 1.5, "Fallback dashboard", "frontend/fallback\n(Streamlit)"),
    band_box(PRESENTATION, 3.5, 1.5, "Explorer", "frontend/explorer: recorded\nanswers, no server"),
    band_box(
        API,
        0,
        2,
        "Dashboard endpoints",
        "GET /api/dashboard/*, GET /app\ndashboard/routes.py, shapes.py",
    ),
    band_box(
        API, 2, 1.6, "Ask endpoints", "POST /ask, POST /ask/stream,\nGET /health: app.py, stream.py"
    ),
    band_box(
        API, 3.6, 1.4, "Request guards", "http_guards.py: 32 KiB cap;\nstartup.py: loopback checks"
    ),
    band_box(ORCHESTRATION, 0, 1, "Routing,\nscreening", "routing.py,\nentities.py,\nsafety.py"),
    band_box(ORCHESTRATION, 1, 1, "Answer checks", "guard_out.py,\nnumbers.py,\nevidence.py"),
    band_box(
        ORCHESTRATION,
        2,
        2,
        "Supervisor graph",
        "graph.py, nodes.py: guard_in, plan,\ntools, synthesize, guard_out, chart",
    ),
    band_box(ORCHESTRATION, 4, 1, "LLM client", "llm.py: fast and\nstrong tiers"),
    band_box(ENGINES, 0, 1, "Named SQL", "database/queries.py,\nread-only role"),
    band_box(ENGINES, 1, 1, "Anomaly scores", "rdl_engine:\nstored GBDT scores"),
    band_box(ENGINES, 2, 1, "Retrieval", "rag_engine:\ndense + BM25"),
    band_box(ENGINES, 3, 1, "Knowledge graph", "atlas_kv: triples\nand vectors"),
    band_box(DATA, 0, 2, "PostgreSQL 16.16", "companies, vendors, transactions,\nanomaly_scores"),
    band_box(DATA, 2, 1, "Qdrant v1.20.2", "tenk_passages"),
    band_box(DATA, 3, 1, "KG files", "data/kg"),
    band_box(DATA, 4, 1, "Checkpoints", "data/checkpoints\n(SQLite)"),
]


def centre(start: float, span: float = 1.0) -> float:
    x, w = col(start, span)
    return x + w / 2


def top(band_y: float) -> float:
    """The top edge of the boxes in a band."""
    return band_y + BAND_H - BAND_TITLE_H - DETAIL_GAP


def _bands(ax) -> None:
    rect(ax, 0.15, 0.2, 5.6, 8.12, dashed=True, fill="none", edge=MUTED)
    text(
        ax,
        0.25,
        8.2,
        "Local machine: every service listens on 127.0.0.1",
        size=7,
        ha="left",
        italic=True,
        color=MUTED,
    )
    for name, (y, fill) in BANDS.items():
        rect(ax, LEFT, y, BAND_W, BAND_H, fill=fill, rounded=0.06)
        text(
            ax,
            LEFT + 0.1,
            y + BAND_H - BAND_TITLE_H / 2 - 0.02,
            name,
            size=7.8,
            bold=True,
            ha="left",
        )
    for x, y, w, h, title, detail in BOXES:
        box(ax, x, y, w, h, title, detail, size=BOX_PT)


def _outside(ax) -> None:
    llm_y = ORCHESTRATION + DETAIL_GAP
    box(
        ax, SIDE_X, llm_y, SIDE_W, 0.8, "LLM provider", "NVIDIA build\nAPI (hosted)", fill="#F8FAFC"
    )
    text(
        ax,
        SIDE_X + SIDE_W / 2,
        llm_y + 0.95,
        "Outside the\nmachine",
        size=7,
        italic=True,
        color=MUTED,
    )
    rect(ax, LEFT, 0.3, BAND_W, 0.5, fill="#F8FAFC", rounded=0.06)
    text(
        ax,
        LEFT + BAND_W / 2,
        0.55,
        OFFLINE_BUILD,
        size=7,
    )


def _request_arrows(ax) -> None:
    """Clients to the API, and the API to the supervisor."""
    app_x, dash_x = centre(0, 2) - 0.35, centre(0, 2)
    arrow(
        ax,
        [(dash_x, PRESENTATION + DETAIL_GAP), (dash_x, top(API))],
        "HTTP",
        at=(dash_x - 0.25, PRESENTATION - 0.12),
    )
    arrow(ax, [(app_x + 0.9, PRESENTATION + DETAIL_GAP), (centre(2, 1.6) - 0.2, top(API))])
    arrow(
        ax,
        [(centre(2, 1.5), PRESENTATION + DETAIL_GAP), (centre(2, 1.6) + 0.1, top(API))],
        "HTTP, SSE",
        at=(centre(2, 1.5) + 0.45, PRESENTATION - 0.12),
    )
    ask_bottom = API + DETAIL_GAP
    arrow(
        ax,
        [(centre(2, 1.6), ask_bottom), (centre(2, 1.6), top(ORCHESTRATION))],
        "graph.answer()",
        at=(centre(2, 1.6) + 0.55, API - 0.12),
    )


def _tool_arrows(ax) -> None:
    """The supervisor's tool calls to the engines, and the engines' reads of the stores."""
    bus_y = ORCHESTRATION - 0.15
    sup_x = centre(2, 2)
    ax.plot([sup_x, sup_x], [ORCHESTRATION + DETAIL_GAP, bus_y], color="#334155", lw=0.9)
    ax.plot([centre(0), centre(3)], [bus_y, bus_y], color="#334155", lw=0.9)
    for c in range(4):
        arrow(ax, [(centre(c), bus_y), (centre(c), top(ENGINES))])
    text(ax, centre(1) + 0.05, bus_y + 0.08, "tool calls", size=6.8)
    for c, target in (
        (0, centre(0, 2) - 0.3),
        (1, centre(0, 2) + 0.3),
        (2, centre(2)),
        (3, centre(3)),
    ):
        arrow(ax, [(centre(c), ENGINES + DETAIL_GAP), (target, top(DATA))])


def _side_arrows(ax) -> None:
    """The LLM call, the thread state, the dashboard's queries and the offline build."""
    bottom = BAND_H - BAND_TITLE_H - DETAIL_GAP
    bus_y = ORCHESTRATION - 0.15
    llm_right = col(4)[0] + col(4)[1]
    arrow(
        ax,
        [
            (llm_right, ORCHESTRATION + bottom / 2 + DETAIL_GAP),
            (SIDE_X, ORCHESTRATION + bottom / 2 + DETAIL_GAP),
        ],
    )
    text(
        ax,
        SIDE_X + SIDE_W / 2,
        ORCHESTRATION - 0.3,
        "HTTPS: only the\nquestion and its\nevidence leave",
        size=6.8,
    )
    arrow(
        ax,
        [
            (centre(3, 1) + 0.35, ORCHESTRATION + DETAIL_GAP),
            (centre(3, 1) + 0.35, bus_y - 0.1),
            (centre(4), bus_y - 0.1),
            (centre(4), top(DATA)),
        ],
        "thread state",
        at=(centre(4), ENGINES + 0.55),
    )
    margin_x = 0.25
    dash_left = col(0, 2)[0]
    arrow(
        ax,
        [
            (dash_left, API + 0.35),
            (margin_x, API + 0.35),
            (margin_x, ENGINES + 0.45),
            (col(0)[0], ENGINES + 0.45),
        ],
        "dash_*\nqueries",
        at=(margin_x, ORCHESTRATION + 0.55),
    )
    arrow(
        ax,
        [(LEFT + BAND_W / 2, 0.8), (LEFT + BAND_W / 2, DATA)],
        "writes",
        at=(LEFT + BAND_W / 2 + 0.3, 0.88),
        dashed=True,
    )


def draw(out_dir: Path) -> None:
    fig, ax = canvas(WIDTH, HEIGHT, "Layered architecture: local-first question answering")
    _bands(ax)
    _outside(ax)
    _request_arrows(ax)
    _tool_arrows(ax)
    _side_arrows(ax)
    save(fig, out_dir, "architecture")
