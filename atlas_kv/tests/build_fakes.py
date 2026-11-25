"""Small CSV inputs, KG files and a fake embedder shared by the knowledge-graph tests."""

import csv
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from atlas_kv import build, index

COMPANY_HEADER = ["company_id", "ticker", "company_name", "sector", "size_tier"]
VENDOR_HEADER = [
    "vendor_id",
    "vendor_name",
    "country",
    "category",
    "onboarded_on",
    "payment_terms_days",
]
TXN_HEADER = [
    "txn_id",
    "company_id",
    "vendor_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "paid_on",
    "amount",
    "payment_method",
]
TICKER_HEADER = ["ticker", "company_name", "sector", "aliases"]
TRIPLE_SCHEMA = pa.schema(
    [
        ("head", pa.string()),
        ("relation", pa.string()),
        ("tail", pa.string()),
        ("ticker", pa.string()),
        ("source", pa.string()),
        ("source_id", pa.string()),
        ("confidence", pa.float64()),
        ("extractor", pa.string()),
    ]
)
DUE = "2023-01-05"
PAID_ON_TIME = "2023-01-05"
PAID_15_LATE = "2023-01-20"
PAID_16_LATE = "2023-01-21"
PAID_LATE = "2023-02-20"

COMPANIES = [("1", "ACM", "Acme Inc.", "Industrials"), ("2", "BET", "Beta Corp", "Health Care")]
TICKERS = [("ACM", "Acme Inc.", "Industrials", "Acme"), ("BET", "Beta Corp", "Health Care", "")]


def triple_row(**kw):
    """One triples-parquet row as a dict; keyword arguments override the defaults."""
    base = {
        "head": "Acme",
        "relation": "supplied_by",
        "tail": "Vendor X",
        "ticker": "ACM",
        "source": "synthetic_db",
        "source_id": "s0",
        "confidence": 1.0,
        "extractor": "atlas_kv.build",
    }
    return {**base, **kw}


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def txn(company, vendor, paid, due=DUE, n=[0]):  # noqa: B006 - a counter for unique ids
    n[0] += 1
    return [str(n[0]), company, vendor, f"INV-{n[0]}", "2022-12-01", due, paid, "10.00", "card"]


def vendor(vid, name):
    return [vid, name, "US", "marketing", "2015-01-05", "30"]


def make_data(tmp_path, txns, vendors=None, companies=COMPANIES, tickers=TICKERS):
    """Write the four CSV inputs; return (data_dir, reference_csv)."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    vendors = vendors if vendors is not None else [vendor("1", "Vendor X"), vendor("2", "Vendor Y")]
    write_csv(
        data_dir / "companies.csv",
        COMPANY_HEADER,
        [[c[0], c[1], c[2], c[3], "M"] for c in companies],
    )
    write_csv(data_dir / "vendors.csv", VENDOR_HEADER, vendors)
    write_csv(data_dir / "transactions.csv", TXN_HEADER, txns)
    reference = tmp_path / "tickers.csv"
    write_csv(reference, TICKER_HEADER, [list(t) for t in tickers])
    return data_dir, reference


def core(tmp_path, txns, **kw):
    data_dir, reference = make_data(tmp_path, txns, **kw)
    return build.core_triples(data_dir, reference)


def of(triples, relation):
    return [t for t in triples if t.relation.value == relation]


def fake_embed(texts):
    fake_embed.calls.append(list(texts))
    return [[float(len(t)), float(t.count("a")), 1.0] for t in texts]


fake_embed.calls = []


def seal_kg(kg_dir) -> None:
    """Write the fingerprint file of the triples and vectors files now in kg_dir."""
    triples_data = (kg_dir / index.TRIPLES_FILE).read_bytes()
    vectors = np.load(kg_dir / index.VECTORS_FILE, allow_pickle=False)
    sealed = json.dumps(index.fingerprint(triples_data, vectors))
    with (kg_dir / index.FINGERPRINT_FILE).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(sealed)


def row(head="Acme", relation="supplied_by", tail="Vendor X", ticker="ACM", source="synthetic_db"):
    return triple_row(
        head=head,
        relation=relation,
        tail=tail,
        ticker=ticker,
        source=source,
        source_id=f"{head}|{tail}",
    )


def write_kg(kg_dir, rows, vectors):
    """Write a triples parquet and a float32 vectors file the way the build does."""
    kg_dir.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows, schema=TRIPLE_SCHEMA)
    pq.write_table(table, kg_dir / index.TRIPLES_FILE)
    np.save(kg_dir / index.VECTORS_FILE, np.asarray(vectors, dtype=np.float32))
    seal_kg(kg_dir)


class FakeEmbedder:
    def __init__(self, vector):
        self.vector = vector
        self.texts = []

    def dense_query(self, text):
        self.texts.append(text)
        return list(self.vector)
