"""The Knowledge graph page's figures, counted from a small made-up ERP export."""

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2023-12-31"


def _graph_data() -> ModuleType:
    path = ROOT / "frontend" / "finance-preview" / "graph_data.py"
    spec = importlib.util.spec_from_file_location("finance_graph_data", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _csv(path: Path, header: str, rows: list[str]) -> None:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8", newline="\n")


def _export(folder: Path) -> None:
    """A shares 8 vendors with B and 7 with C; A pays vendor 1 late by the rule, not vendor 2."""
    companies = ["1,AAA,Alpha Inc.", "2,BBB,Beta Corp.", "3,CCC,Gamma Co."]
    _csv(folder / "companies.csv", "company_id,ticker,company_name", companies)
    vendors = [f"{v},Vendor {v},travel" for v in range(1, 10)]
    _csv(folder / "vendors.csv", "vendor_id,vendor_name,category", vendors)
    tx = [
        "1,1,2023-01-01,2023-01-31,2023-02-16",  # 16 days late
        "1,1,2023-02-01,2023-03-03,",  # unpaid: an invoice, not late
        "1,2,2023-01-01,2023-01-31,2023-02-15",  # exactly 15 days: not late
        "1,9,2024-01-02,2024-02-01,2024-03-30",  # after the as-of date: left out
        *(f"1,{v},2023-05-01,2023-05-31,2023-05-31" for v in range(3, 9)),
        *(f"2,{v},2023-05-01,2023-05-31,2023-05-31" for v in range(1, 9)),
        *(f"3,{v},2023-05-01,2023-05-31,2023-05-31" for v in range(2, 9)),
    ]
    header = "company_id,vendor_id,invoice_date,due_date,paid_on"
    _csv(folder / "transactions.csv", header, tx)


def test_graph_block_counts_suppliers_late_vendors_and_shared_vendors(tmp_path: Path) -> None:
    # catches 15 days counted as late, an unpaid invoice counted as late, an invoice after the
    # as-of date counted, a pair with fewer than 8 vendors in common linked, and the first
    # partner's vendors in common missing
    _export(tmp_path)
    block = _graph_data().graph_block(tmp_path, AS_OF)
    rows = {row[0]: row for row in block["companies"]["rows"]}
    _, name, suppliers, shares, top = rows["AAA"]
    assert name == "Alpha Inc."
    assert [s[0] for s in suppliers] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert suppliers[0] == [1, 2, 1, True]
    assert suppliers[1] == [2, 1, 0, False]
    assert shares == [["BBB", 8]]
    assert top == [1, 2, 3, 4, 5, 6, 7, 8]
    assert rows["CCC"][3] == []
    assert 9 not in {row[0] for row in block["vendors"]["rows"]}
