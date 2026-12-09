"""Write the Knowledge graph page's figures for every company into data.json.

The figures come from the synthetic ERP export the demo database was loaded from
(data/companies.csv, vendors.csv and transactions.csv), counted up to data.json's as-of date
with the knowledge-graph build's own rules: an invoice is late when paid more than 15 days after
its due date, a vendor is paid late when at least half of its invoices were, and two companies
share vendors when at least 8 vendors invoiced both.
Run: uv run python frontend/finance-preview/graph_data.py
"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from atlas_kv import build  # noqa: E402

DATA = Path(__file__).resolve().parent / "data.json"
KEY = "graph"
VENDOR_COLUMNS = ["vendor_id", "vendor_name", "category"]
COMPANY_COLUMNS = ["ticker", "company_name", "suppliers", "shares", "top_shared_vendor_ids"]
Partner = tuple[str, list[int]]


def _shared(stats: pd.DataFrame) -> dict[str, list[Partner]]:
    """For each company, the other companies with enough vendors in common, and those vendor ids."""
    pairs = stats[["company_id", "vendor_id"]]
    both = pairs.merge(pairs, on="vendor_id", suffixes=("_a", "_b"))
    both = both[both["company_id_a"] != both["company_id_b"]]
    out: dict[str, list[Partner]] = {}
    for (a, b), group in both.groupby(["company_id_a", "company_id_b"]):
        ids = sorted(int(v) for v in group["vendor_id"])
        if len(ids) >= build.MIN_SHARED_VENDORS:
            out.setdefault(str(a), []).append((str(b), ids))
    return out


def _company_row(
    company_id: str,
    own: pd.DataFrame,
    partners: list[Partner],
    companies: pd.DataFrame,
    vendor_names: dict[str, str],
) -> list[object]:
    """One company: its suppliers by vendor name, its partners by vendors in common, then name."""
    names = dict(zip(companies["company_id"], companies["company_name"], strict=True))
    tickers = dict(zip(companies["company_id"], companies["ticker"], strict=True))
    own = own.assign(name=own["vendor_id"].map(vendor_names)).sort_values("name", kind="stable")
    suppliers = [
        [
            int(r.vendor_id),
            int(r.invoices),
            int(r.late),
            bool(r.late / r.invoices >= build.LATE_SHARE),
        ]
        for r in own.itertuples(index=False)
    ]
    ranked = sorted(partners, key=lambda p: (-len(p[1]), names[p[0]]))
    shares = [[tickers[b], len(ids)] for b, ids in ranked]
    top = ranked[0][1] if ranked else []
    return [tickers[company_id], names[company_id], suppliers, shares, top]


def graph_block(data_dir: Path, as_of: str) -> dict[str, object]:
    """The graph figures of every company with at least one invoice up to as_of (YYYY-MM-DD)."""
    companies = build._read_csv(
        data_dir / "companies.csv", ["company_id", "ticker", "company_name"]
    ).drop_duplicates("company_id")
    vendors = build._read_csv(data_dir / "vendors.csv", VENDOR_COLUMNS)
    tx = build._read_csv(
        data_dir / "transactions.csv",
        ["company_id", "vendor_id", "invoice_date", "due_date", "paid_on"],
    )
    stats = build._pair_stats(tx[tx["invoice_date"] <= as_of])
    stats = stats[stats["company_id"].isin(companies["company_id"])]
    vendor_names = dict(zip(vendors["vendor_id"], vendors["vendor_name"], strict=True))
    shared = _shared(stats)
    rows = [
        _company_row(str(cid), own, shared.get(str(cid), []), companies, vendor_names)
        for cid, own in stats.groupby("company_id")
    ]
    used = vendors[vendors["vendor_id"].isin(stats["vendor_id"])]
    vendor_rows = sorted([int(v.vendor_id), v.vendor_name, v.category] for v in used.itertuples())
    return {
        "vendors": {"columns": VENDOR_COLUMNS, "rows": vendor_rows},
        "companies": {"columns": COMPANY_COLUMNS, "rows": sorted(rows, key=lambda r: str(r[1]))},
    }


def main() -> int:
    """Rewrite data.json's graph block; return the exit code."""
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
        data[KEY] = graph_block(build.DATA_DIR, data["meta"]["as_of"])
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        DATA.write_text(text, encoding="utf-8", newline="\n")
    except build.BuildError as exc:
        print(f"graph_data: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"graph_data: data.json could not be updated ({type(exc).__name__})", file=sys.stderr)
        return 1
    count = len(data[KEY]["companies"]["rows"])
    print(f"Wrote the graph figures of {count} companies into data.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
