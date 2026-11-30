"""Build the knowledge graph files from the synthetic ERP tables and the reference tickers."""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ValidationError

from atlas_kv import index
from atlas_kv.api import Triple
from atlas_kv.schema import Relation

REPO_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_DIR / "data"
REFERENCE_CSV = REPO_DIR / "data_pipeline" / "reference" / "tickers.csv"
CLEANED = DATA_DIR / "processed" / "cleaned_10k_reports.parquet"
M5_FILE = "triples_10k.parquet"

LATE_DAYS = 15
LATE_SHARE = 0.5
MIN_SHARED_VENDORS = 8
EXTRACTOR = "atlas_kv.build"
CONFIDENCE = 1.0
MAX_LABELS_IN_NOTE = 5
DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
DATE_FORMAT = "%Y-%m-%d"
SYNTH_HINT = "run `uv run python -m data_pipeline.synth --out-dir data`."
TEMP_SUFFIX = ".tmp"

SCHEMA = pa.schema(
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


class BuildError(Exception):
    """A build failure; its text is one friendly line."""


@dataclass(frozen=True)
class BuildReport:
    """What a build wrote."""

    core: int
    by_relation: dict[str, int]
    merged: int
    total: int
    notes: tuple[str, ...]


def triple_text(t: Triple) -> str:
    """Return the text that is embedded for a triple: head, the relation's words, tail."""
    return f"{t.head} {t.relation.value.replace('_', ' ')} {t.tail}"


def _read_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    """Read the named columns of a CSV as text; a missing file or column is a BuildError."""
    try:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    except FileNotFoundError as exc:
        raise BuildError(f"{path.name} is missing: {SYNTH_HINT}") from exc
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise BuildError(f"{path.name} could not be read as a CSV file.") from exc
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise BuildError(f"{path.name} could not be opened: {reason}.") from exc
    for column in columns:
        if column not in frame.columns:
            raise BuildError(f"{path.name} has no column {column}.")
    return frame[columns]


def _dates(values: pd.Series, name: str, allow_empty: bool) -> pd.Series:
    """Parse YYYY-MM-DD text; empty text is NaT when allowed; anything else is a BuildError."""
    empty = values == ""
    shaped = values.str.fullmatch(DATE_PATTERN)
    if not (shaped | (empty & allow_empty)).all():
        raise BuildError(f"transactions.csv has a {name} that is not a YYYY-MM-DD date.")
    try:
        return pd.to_datetime(values.where(~empty), format=DATE_FORMAT, errors="raise")
    except ValueError as exc:
        raise BuildError(f"transactions.csv has a {name} that is not a valid date.") from exc


def _pair_stats(tx: pd.DataFrame) -> pd.DataFrame:
    """Count invoices and late invoices per (company_id, vendor_id)."""
    due = _dates(tx["due_date"], "due_date", allow_empty=False)
    paid = _dates(tx["paid_on"], "paid_on", allow_empty=True)
    late = (paid - due).dt.days > LATE_DAYS
    pairs = tx[["company_id", "vendor_id"]].assign(late=late)
    grouped = pairs.groupby(["company_id", "vendor_id"], sort=False)
    stats = grouped.agg(invoices=("late", "size"), late=("late", "sum"))
    return stats.reset_index()


def _shared_vendor_pairs(stats: pd.DataFrame) -> pd.DataFrame:
    """Return ordered (company_a, company_b) pairs with enough distinct vendors in common."""
    pairs = stats[["company_id", "vendor_id"]]
    both = pairs.merge(pairs, on="vendor_id", suffixes=("_a", "_b"))
    both = both[both["company_id_a"] != both["company_id_b"]]
    counts = both.groupby(["company_id_a", "company_id_b"]).size()
    return counts[counts >= MIN_SHARED_VENDORS].reset_index()[["company_id_a", "company_id_b"]]


class _Collector:
    """Builds triples through the Triple model and counts the ones it rejects."""

    def __init__(self) -> None:
        self.triples: list[Triple] = []
        self.rejected: list[str] = []

    def add(self, label: str, **fields: object) -> None:
        """Keep the triple when it validates; otherwise remember its label."""
        try:
            self.triples.append(
                Triple(confidence=CONFIDENCE, extractor=EXTRACTOR, **fields)  # type: ignore[arg-type]
            )
        except ValidationError:
            self.rejected.append(label)

    def note(self) -> str | None:
        """One line naming how many triples were left out, or None."""
        if not self.rejected:
            return None
        shown = ", ".join(self.rejected[:MAX_LABELS_IN_NOTE])
        more = ", ..." if len(self.rejected) > MAX_LABELS_IN_NOTE else ""
        count = len(self.rejected)
        what = "triple whose tail is a number" if count == 1 else "triples whose tail is a number"
        return f"Left out {count} {what} ({shown}{more})."


def _sector_triples(reference_csv: Path, out: _Collector) -> None:
    ref = _read_csv(reference_csv, ["ticker", "company_name", "sector"])
    for row in ref.itertuples(index=False):
        out.add(
            f"sector {row.sector}",
            head=row.company_name,
            relation=Relation.operates_in_sector,
            tail=row.sector,
            ticker=row.ticker or None,
            source="reference",
            source_id=f"tickers.csv:{row.ticker}",
        )


def _vendor_triples(
    stats: pd.DataFrame, companies: pd.DataFrame, vendors: pd.DataFrame, out: _Collector
) -> None:
    names = dict(zip(vendors["vendor_id"], vendors["vendor_name"], strict=False))
    comp = companies.drop_duplicates("company_id").set_index("company_id")
    for row in stats.itertuples(index=False):
        late_pair = row.late / row.invoices >= LATE_SHARE
        for relation in (Relation.supplied_by, Relation.pays_late_to):
            if relation is Relation.pays_late_to and not late_pair:
                continue
            out.add(
                f"vendor {row.vendor_id}",
                head=comp.at[row.company_id, "company_name"],
                relation=relation,
                tail=names[row.vendor_id],
                ticker=comp.at[row.company_id, "ticker"] or None,
                source="synthetic_db",
                source_id=f"company:{row.company_id}|vendor:{row.vendor_id}",
            )


def _shared_triples(stats: pd.DataFrame, companies: pd.DataFrame, out: _Collector) -> None:
    comp = companies.drop_duplicates("company_id").set_index("company_id")
    for row in _shared_vendor_pairs(stats).itertuples(index=False):
        out.add(
            f"company {row.company_id_b}",
            head=comp.at[row.company_id_a, "company_name"],
            relation=Relation.shares_vendor_with,
            tail=comp.at[row.company_id_b, "company_name"],
            ticker=comp.at[row.company_id_a, "ticker"] or None,
            source="synthetic_db",
            source_id=f"company:{row.company_id_a}|company:{row.company_id_b}",
        )


def _sort_key(t: Triple) -> tuple[str, str, str, str]:
    return (t.head, t.relation.value, t.tail, t.source_id)


def core_triples(data_dir: Path, reference_csv: Path) -> tuple[list[Triple], tuple[str, ...]]:
    """Derive the sector, supplier, late-payment and shared-vendor triples, with notes."""
    companies = _read_csv(data_dir / "companies.csv", ["company_id", "ticker", "company_name"])
    vendors = _read_csv(data_dir / "vendors.csv", ["vendor_id", "vendor_name"])
    tx = _read_csv(
        data_dir / "transactions.csv", ["company_id", "vendor_id", "due_date", "paid_on"]
    )
    known = tx["company_id"].isin(companies["company_id"]) & tx["vendor_id"].isin(
        vendors["vendor_id"]
    )
    notes: list[str] = []
    if not known.all():
        count = int((~known).sum())
        notes.append(f"Left out {count} transactions whose company or vendor has no row.")
    out = _Collector()
    _sector_triples(reference_csv, out)
    stats = _pair_stats(tx[known])
    _vendor_triples(stats, companies, vendors, out)
    _shared_triples(stats, companies, out)
    if (rejected := out.note()) is not None:
        notes.append(rejected)
    return sorted(out.triples, key=_sort_key), tuple(notes)


def _tenk_problem(triple: Triple, cleaned_rows: dict[str, tuple[str, str]]) -> str | None:
    """Return why a tenk triple does not match the cleaned filings, or None."""
    found = cleaned_rows.get(triple.source_id)
    if found is None:
        return "its source_id is not a cleaned row_id"
    company_name, context = found
    if triple.tail.casefold() not in context.casefold():
        return "its tail is not in the filing text"
    if triple.head != company_name:
        return "its head is not the filing's company"
    return None


def _cleaned_rows(cleaned: Path) -> dict[str, tuple[str, str]] | None:
    """Map row_id text to (company_name, context); None when the file cannot be read."""
    try:
        table = pq.read_table(cleaned, columns=["row_id", "company_name", "context"])
    except (OSError, KeyError, ValueError, pa.ArrowException):
        return None
    rows: dict[str, tuple[str, str]] = {}
    for row in table.to_pylist():
        rows.setdefault(str(row["row_id"]), (row["company_name"] or "", row["context"] or ""))
    return rows


def m5_triples(path: Path, cleaned: Path) -> tuple[list[Triple], str]:
    """Read the extracted 10-K triples; any invalid row means none are merged."""
    if not path.is_file():
        return [], f"{M5_FILE} not found; nothing merged."
    try:
        raw = pq.read_table(path).to_pylist()
    except (OSError, ValueError, OverflowError, pa.ArrowException):
        return [], f"{path.name} could not be read; nothing merged."
    triples: list[Triple] = []
    cleaned_rows: dict[str, tuple[str, str]] | None = None
    for position, row in enumerate(raw):
        try:
            triple = Triple.model_validate(row)
        except ValidationError:
            return [], f"{path.name} not merged: row {position} is not a valid triple."
        if triple.source == "tenk":
            cleaned_rows = _cleaned_rows(cleaned) if cleaned_rows is None else cleaned_rows
            if cleaned_rows is None:
                return [], f"{path.name} not merged: the cleaned filings could not be read."
            if problem := _tenk_problem(triple, cleaned_rows):
                return [], f"{path.name} not merged: row {position}: {problem}."
        triples.append(triple)
    return triples, f"Merged {len(triples)} triples from {path.name}."


def _row(t: Triple) -> dict[str, object]:
    return {**t.model_dump(), "relation": t.relation.value}


def _write_all(out_dir: Path, writers: list[tuple[str, Callable[[object], None]]]) -> None:
    """Write each file to a temp name in out_dir, then move them into place in order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    temps = [out_dir / f"{name}{TEMP_SUFFIX}" for name, _ in writers]
    try:
        for temp, (_, write) in zip(temps, writers, strict=True):
            write(temp)
        for temp, (name, _) in zip(temps, writers, strict=True):
            os.replace(temp, out_dir / name)
    finally:
        for temp in temps:
            temp.unlink(missing_ok=True)


def _parquet_bytes(triples: list[Triple]) -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist([_row(t) for t in triples], schema=SCHEMA), sink)
    return sink.getvalue().to_pybytes()


def _save_bytes(data: bytes) -> Callable[[Path], None]:
    def write(temp: Path) -> None:
        temp.write_bytes(data)

    return write


def _fingerprint_text(triples_data: bytes, vectors: np.ndarray) -> bytes:
    text = json.dumps(index.fingerprint(triples_data, vectors), indent=2, sort_keys=True)
    return f"{text}\n".encode()


def _save_vectors(vectors: np.ndarray) -> Callable[[Path], None]:
    def write(temp: Path) -> None:
        with open(temp, "wb") as handle:
            np.save(handle, vectors)

    return write


def _embed_all(
    triples: list[Triple], embed: Callable[[list[str]], list[list[float]]], dim: int
) -> np.ndarray:
    texts = [triple_text(t) for t in triples]
    raw = embed(texts) if texts else []
    if len(raw) != len(texts):
        raise BuildError("The embedder returned a different number of vectors than triples.")
    return np.asarray(raw, dtype=np.float32).reshape(len(texts), dim if not texts else -1)


def build(
    data_dir: Path = DATA_DIR,
    out_dir: Path = index.KG_DIR,
    reference_csv: Path = REFERENCE_CSV,
    cleaned: Path = CLEANED,
    embed: Callable[[list[str]], list[list[float]]] | None = None,
) -> BuildReport:
    """Build the triples, embed them and write the knowledge graph files into out_dir."""
    core, notes = core_triples(data_dir, reference_csv)
    merged, m5_note = m5_triples(out_dir / M5_FILE, cleaned)
    dim = 0
    if embed is None:
        from rag_engine import embedding

        embedder = embedding.get_embedder()
        embed, dim = embedder.dense_passages, embedder.dim
    everything = core + merged
    vectors = _embed_all(everything, embed, dim)
    try:
        served = _parquet_bytes(everything)
        _write_all(
            out_dir,
            [
                (index.VECTORS_FILE, _save_vectors(vectors)),
                (index.TRIPLES_FILE, _save_bytes(served)),
                (index.CORE_FILE, _save_bytes(_parquet_bytes(core))),
                (index.FINGERPRINT_FILE, _save_bytes(_fingerprint_text(served, vectors))),
            ],
        )
    except OSError as exc:
        raise BuildError(
            f"Could not write the knowledge graph files: {exc.strerror or type(exc).__name__}"
        ) from exc
    by_relation: dict[str, int] = {}
    for t in core:
        by_relation[t.relation.value] = by_relation.get(t.relation.value, 0) + 1
    return BuildReport(
        core=len(core),
        by_relation=by_relation,
        merged=len(merged),
        total=len(everything),
        notes=(*notes, m5_note),
    )
