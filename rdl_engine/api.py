"""Public interface of the anomaly engine: scored transactions and offline training."""

import datetime

from pydantic import BaseModel

from database.queries import QueryParamsError
from rdl_engine import store


class AnomalyHit(BaseModel):
    """A transaction flagged as anomalous."""

    transaction_id: str
    ticker: str
    vendor_id: int
    vendor_name: str
    amount: float
    invoice_date: datetime.date
    score: float
    reasons: list[str]
    model_version: str
    paid_on: datetime.date | None = None


class TrainReport(BaseModel):
    """Summary of one training and scoring run."""

    model_version: str
    auprc: float
    n_train: int
    n_test: int
    notes: str = ""


def top_anomalies(ticker: str | None = None, k: int = 10) -> list[AnomalyHit]:
    """Return the k highest-scoring anomalies from the anomaly_scores table."""
    if ticker is not None and not isinstance(ticker, str):
        raise QueryParamsError("Parameter ticker must be a string.")
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise QueryParamsError("Parameter k must be a non-negative integer.")
    return [
        AnomalyHit(
            transaction_id=str(row["txn_id"]),
            ticker=row["ticker"],
            vendor_id=row["vendor_id"],
            vendor_name=row["vendor_name"],
            amount=float(row["amount"]),
            invoice_date=row["invoice_date"],
            score=float(row["score"]),
            reasons=row["reasons"],
            model_version=row["model_version"],
            paid_on=row.get("paid_on"),
        )
        for row in store.read_top(ticker, k)
    ]


def train_and_score(db_url: str) -> TrainReport:
    """Train the model and score all transactions (offline batch)."""
    from rdl_engine import train

    return train.run(db_url)
