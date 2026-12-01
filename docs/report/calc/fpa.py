"""IFPUG function point analysis: rate each function, then UFP, TDI, VAF and AFP."""

from docs.report.calc.files import STR, TEXT, CalcError, check, md_table, need, num, whole

LEVELS = ("Low", "Average", "High")
# One matrix shape for every function type: rows are the RET/FTR band, columns the DET band.
MATRIX = (("Low", "Low", "Average"), ("Low", "Average", "High"), ("Average", "High", "High"))
# Upper edges of the first two bands: (size edges, DET edges).
BANDS = {
    "ILF": ((1, 5), (19, 50)),
    "EIF": ((1, 5), (19, 50)),
    "EI": ((1, 2), (4, 15)),
    "EO": ((1, 3), (5, 19)),
    "EQ": ((1, 3), (5, 19)),
}
WEIGHTS = {
    "ILF": (7, 10, 15),
    "EIF": (5, 7, 10),
    "EI": (3, 4, 6),
    "EO": (4, 5, 7),
    "EQ": (3, 4, 6),
}
SIZE_FIELD = {"ILF": "ret", "EIF": "ret", "EI": "ftr", "EO": "ftr", "EQ": "ftr"}
GSC_COUNT = 14
MAX_RATING = 5
VAF_BASE = 0.65
VAF_STEP = 0.01
SCHEMA = {
    "items": [{"id": TEXT, "kind": TEXT, "name": TEXT, "from": [TEXT]}],
    "gsc": [{"id": TEXT, "name": TEXT, "reason": STR}],
    "not_counted?": [{"name": TEXT, "reason": TEXT}],
}


def _band(value: int, edges: tuple[int, int]) -> int:
    return 0 if value <= edges[0] else 1 if value <= edges[1] else 2


def complexity(kind: str, det: int, size: int) -> str:
    """Low, Average or High for a function of this type, DET count and RET/FTR count."""
    size_edges, det_edges = BANDS[kind]
    return MATRIX[_band(size, size_edges)][_band(det, det_edges)]


def weight(kind: str, level: str) -> int:
    """Unadjusted function points for a function type at a complexity level."""
    return WEIGHTS[kind][LEVELS.index(level)]


def vaf(tdi: int) -> float:
    """Value adjustment factor: VAF = 0.65 + 0.01 × TDI."""
    return VAF_BASE + VAF_STEP * tdi


def _rate_item(item: dict) -> dict:
    item_id = need(item, "id", "fpa item")
    kind = need(item, "kind", item_id)
    if kind not in WEIGHTS:
        raise CalcError(f"{item_id}: unknown function type '{kind}'")
    if not need(item, "from", item_id):
        raise CalcError(f"{item_id}: names no source in 'from'")
    field = SIZE_FIELD[kind]
    det = whole(need(item, "det", item_id), f"{item_id} det", 1)
    size = whole(need(item, field, item_id), f"{item_id} {field}", 1 if field == "ret" else 0)
    level = complexity(kind, det, size)
    return {**item, "size": size, "level": level, "weight": weight(kind, level)}


def _check_gsc(gsc: list) -> list[dict]:
    if len(gsc) != GSC_COUNT:
        raise CalcError(f"fpa.json: expected {GSC_COUNT} general system characteristics")
    for entry in gsc:
        where = need(entry, "id", "gsc")
        whole(need(entry, "rating", where), f"{where} rating", 0, MAX_RATING)
        if not need(entry, "reason", where):
            raise CalcError(f"{where}: needs a reason")
    return gsc


def count(data: dict) -> dict:
    """Rate every item and compute UFP, TDI, VAF and AFP."""
    check(data, SCHEMA, "fpa.json")
    items = [_rate_item(item) for item in data["items"]]
    if not items:
        raise CalcError("fpa.json: list at least one counted function")
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise CalcError("fpa.json: an item id is used twice")
    gsc = _check_gsc(need(data, "gsc", "fpa.json"))
    ufp = sum(item["weight"] for item in items)
    tdi = sum(entry["rating"] for entry in gsc)
    return {
        "items": items,
        "gsc": gsc,
        "not_counted": data.get("not_counted", []),
        "ufp": ufp,
        "tdi": tdi,
        "vaf": vaf(tdi),
        "afp": ufp * vaf(tdi),
    }


def _by_type(items: list[dict]) -> list[tuple[str, list[int], int]]:
    """Per function type: the count at each level and the type's unadjusted points."""
    out = []
    for kind, weights in WEIGHTS.items():
        counts = [sum(1 for i in items if i["kind"] == kind and i["level"] == lv) for lv in LEVELS]
        out.append((kind, counts, sum(n * w for n, w in zip(counts, weights, strict=True))))
    return out


def _summary_rows(by_type: list[tuple[str, list[int], int]]) -> list[list[object]]:
    rows = []
    for kind, counts, total in by_type:
        terms = " + ".join(f"{n} × {w}" for n, w in zip(counts, WEIGHTS[kind], strict=True))
        rows.append([kind, *counts, f"{terms} = {total}"])
    return rows


def _sources(refs: list[str]) -> str:
    """The From cell: each file or contract reference as code, one per line."""
    return "<br>".join(f"`{ref}`" for ref in refs)


def render(result: dict) -> str:
    """Markdown with every counted item, the UFP sum, the GSC ratings, TDI, VAF and AFP."""
    items = result["items"]
    item_rows = [
        [i["id"], i["kind"], i["name"], _sources(i["from"]), i["size"], i["det"], i["level"]]
        + [i["weight"]]
        for i in items
    ]
    gsc_rows = [[g["id"], g["name"], g["rating"], g["reason"]] for g in result["gsc"]]
    ratings = " + ".join(str(g["rating"]) for g in result["gsc"])
    by_type = _by_type(items)
    ufp_terms = " + ".join(str(total) for _, _, total in by_type)
    parts = [
        "# Function Point Analysis (IFPUG)",
        "RET/FTR = record element types for ILF/EIF, file types referenced for EI/EO/EQ.",
        "## Counted functions",
        md_table(
            ["ID", "Type", "Function", "From", "RET/FTR", "DET", "Complexity", "UFP"], item_rows
        ),
        "## Unadjusted function points",
        md_table(["Type", "Low", "Average", "High", "Count × weight"], _summary_rows(by_type)),
        f"UFP = {ufp_terms} = {result['ufp']}",
        "## General system characteristics (0 to 5)",
        md_table(["ID", "Characteristic", "Rating", "Reason"], gsc_rows),
        f"TDI = {ratings} = {result['tdi']}",
        f"VAF = 0.65 + 0.01 × {result['tdi']} = {num(result['vaf'])}",
        f"AFP = UFP × VAF = {result['ufp']} × {num(result['vaf'])} = {num(result['afp'])}",
    ]
    if result["not_counted"]:
        rows = [[n["name"], n["reason"]] for n in result["not_counted"]]
        parts += ["## Considered and not counted", md_table(["Item", "Reason"], rows)]
    return "\n\n".join(parts) + "\n"
