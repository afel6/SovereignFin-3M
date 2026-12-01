"""Cause-and-effect (fishbone) diagram of the problem (report section 5.4).

The effect, the six groups, their causes and the evidence of each cause (grouped under each
bone) are those of the fishbone table in docs/report/sections/04-fact-finding-requirements.md;
DR-nn are the rows of its document-review table.
"""

from pathlib import Path

from drawing import INK, LINE, MUTED, canvas, rect, save, text

WIDTH, HEIGHT = 7.4, 5.9
SPINE_Y = 3.05
SPINE_X0 = 0.2
EFFECT_X, EFFECT_W, EFFECT_H = 5.95, 1.35, 1.5
BONE_DX = 0.8  # how far left a category bone reaches from where it meets the spine
BONE_DY = 1.85  # how far up or down a category bone reaches from the spine
CAUSE_PT = 6.8
CAUSE_STEP = 0.55  # vertical space between causes on one bone (room for four lines)
LABEL_W, LABEL_H = 1.25, 0.24
EFFECT = (
    "Analysts cannot\nget fast, trustworthy\nanswers that combine\n10-K filings with\nERP records"
)
# Group -> (x where its bone meets the spine, 1 above / -1 below, evidence, causes).
GROUPS = {
    "Data": (
        2.0,
        1,
        "DR-03; team analysis",
        (
            "Filings are long and noisy\n(invisible characters,\nleftover tags, duplicates)"
            "\n[DR-03]",
            "ERP records sit apart\nfrom the filings\n[team analysis]",
            "Many questions do not\nname the company\n[DR-03]",
        ),
    ),
    "Technology": (
        3.75,
        1,
        "DR-04; team analysis; slides",
        (
            "A language model can state\na figure no source holds\n[team analysis; slides]",
            "Keyword search misses\nparaphrases\n[team analysis]",
            "Knowledge-graph methods\nbuilt into the model\nneed large GPUs\n[DR-04]",
        ),
    ),
    "Process": (
        5.5,
        1,
        "team analysis; slides",
        (
            "Invoice review by hand is\nslow, so red flags are\nfound late\n[team analysis]",
            "Reported figures are\nhard to check again\n[team analysis; slides]",
        ),
    ),
    "People": (
        2.0,
        -1,
        "team analysis",
        (
            "Analysts are rarely\nSQL users\n[team analysis]",
            "Reviewers face more\ninvoices than they can\ncheck one by one\n[team analysis]",
        ),
    ),
    "Security and law": (
        3.75,
        -1,
        "DR-10; team analysis; slides",
        (
            "KVKK limits what may\nleave the organisation\n[DR-10; slides]",
            "SQL written by a model\ncould change or leak data\n[team analysis]",
            "Questions can carry\ninjected instructions\n[team analysis]",
        ),
    ),
    "Cost": (
        5.5,
        -1,
        "DR-04, DR-06; team analysis",
        (
            # The tag wraps inside its brackets so it stays clear of the Security bone.
            "Paid model APIs and GPUs\nexceed a student budget\n"
            "[DR-04: GPU need;\nteam analysis: budget]",
            "The free model tier gives\nno stated rate limit\n[DR-06]",
        ),
    ),
}
KEY = (
    "Evidence under each group and in brackets after each cause: DR-nn = a row of the "
    "document-review table in 5.4;\nteam analysis = the team's own reasoning, not a reviewed "
    "document; slides = also said on the slide 'SovereignFin-3M: the problem'\nin the team's "
    "slides (docs/presentation/core/slides.md)."
)


def _bone(ax, name: str, group: tuple) -> None:
    """One group: a slanted bone from the spine, its label and evidence at the far end, causes."""
    join_x, side, evidence, causes = group
    end_x, end_y = join_x - BONE_DX, SPINE_Y + side * BONE_DY
    ax.plot([join_x, end_x], [SPINE_Y, end_y], color=LINE, lw=1.2, zorder=3)
    label_y = end_y + side * 0.2
    rect(ax, end_x - LABEL_W / 2, label_y - LABEL_H / 2, LABEL_W, LABEL_H, fill="#EEF2FF")
    text(ax, end_x, label_y, name, size=7.8, bold=True)
    text(ax, end_x, label_y + side * 0.24, f"({evidence})", size=6.4, color=MUTED, italic=True)
    for i, cause in enumerate(causes):
        y = end_y - side * (0.3 + i * CAUSE_STEP)
        x = join_x - BONE_DX * abs(y - SPINE_Y) / BONE_DY
        ax.plot([x - 0.1, x], [y, y], color=MUTED, lw=0.7, zorder=3)
        text(ax, x - 0.13, y, cause, size=CAUSE_PT, ha="right", color=INK)


def draw(out_dir: Path) -> None:
    fig, ax = canvas(WIDTH, HEIGHT, "Cause-and-effect (fishbone) diagram of the problem")
    ax.annotate(
        "",
        xy=(EFFECT_X, SPINE_Y),
        xytext=(SPINE_X0, SPINE_Y),
        arrowprops={"arrowstyle": "-|>", "color": LINE, "lw": 1.6, "mutation_scale": 12},
    )
    rect(ax, EFFECT_X, SPINE_Y - EFFECT_H / 2, EFFECT_W, EFFECT_H, fill="#FEF2F2", rounded=0.06)
    text(ax, EFFECT_X + EFFECT_W / 2, SPINE_Y, EFFECT, size=7.4, bold=True)
    for name, group in GROUPS.items():
        _bone(ax, name, group)
    text(ax, 0.2, 0.1, KEY, size=6.2, ha="left", va="bottom", color=MUTED)
    save(fig, out_dir, "fishbone")
