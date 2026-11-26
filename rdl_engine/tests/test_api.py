"""Contract tests for rdl_engine/api.py (docs/contracts.md, RDL engine API)."""

import datetime
import inspect
import subprocess
import sys
import typing
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from database.queries import DatabaseUnavailableError, QueryParamsError
from rdl_engine import api

HIT = {
    "transaction_id": "t1",
    "ticker": "ABC",
    "vendor_id": 7,
    "vendor_name": "Vendor",
    "amount": 12.5,
    "invoice_date": "2023-01-05",
    "score": 0.9,
    "reasons": ["late"],
    "model_version": "v1",
    "paid_on": "2023-02-01",
}


def test_anomaly_hit_fields_exact():
    """Fails if a field is renamed, added, dropped or reordered."""
    assert list(api.AnomalyHit.model_fields) == list(HIT)


def test_anomaly_hit_without_paid_on_has_none():
    """Fails if paid_on is required, or an unpaid invoice gets a date."""
    hit = api.AnomalyHit(**{k: v for k, v in HIT.items() if k != "paid_on"})
    assert hit.paid_on is None


def test_anomaly_hit_date_parsed():
    """Fails if invoice_date stays a string."""
    hit = api.AnomalyHit(**HIT)
    assert hit.invoice_date == datetime.date(2023, 1, 5)
    assert type(hit.invoice_date) is datetime.date


def test_anomaly_hit_bad_date_refused():
    """Fails if invoice_date is not validated."""
    with pytest.raises(ValidationError):
        api.AnomalyHit(**{**HIT, "invoice_date": "not a date"})


def test_anomaly_hit_vendor_id_int():
    """Fails if vendor_id is typed as a string."""
    assert typing.get_type_hints(api.AnomalyHit)["vendor_id"] is int


def test_train_report_fields_and_default():
    """Fails if fields differ or notes has no empty-string default."""
    assert list(api.TrainReport.model_fields) == [
        "model_version",
        "auprc",
        "n_train",
        "n_test",
        "notes",
    ]
    r = api.TrainReport(model_version="v1", auprc=0.5, n_train=10, n_test=2)
    assert r.notes == ""


def test_top_anomalies_signature():
    """Fails if names, order, defaults or annotations differ from the spec."""
    sig = inspect.signature(api.top_anomalies)
    assert list(sig.parameters) == ["ticker", "k"]
    assert sig.parameters["ticker"].default is None
    assert sig.parameters["k"].default == 10
    hints = typing.get_type_hints(api.top_anomalies)
    assert hints["ticker"] == (str | None)
    assert hints["k"] is int
    assert hints["return"] == list[api.AnomalyHit]


def test_train_and_score_signature():
    """Fails if train_and_score takes other parameters or returns another type."""
    sig = inspect.signature(api.train_and_score)
    assert list(sig.parameters) == ["db_url"]
    hints = typing.get_type_hints(api.train_and_score)
    assert hints["db_url"] is str
    assert hints["return"] is api.TrainReport


REPO_ROOT = Path(__file__).resolve().parents[2]
SUBPROCESS_LIMIT_SECONDS = 300
BIG_ID = 2**60
ROW = {
    "txn_id": BIG_ID,
    "ticker": "ABC",
    "vendor_id": 7,
    "vendor_name": "Vendor",
    "amount": Decimal("12.50"),
    "invoice_date": datetime.date(2023, 1, 5),
    "score": Decimal("0.25"),
    "reasons": ["Paid on a weekend"],
    "model_version": "rdl-gbdt-r1",
}


@pytest.fixture
def read_top(monkeypatch):
    """Replace store.read_top with a recorder returning no rows."""
    calls = []

    def fake(ticker, k):
        calls.append((ticker, k))
        return []

    monkeypatch.setattr("rdl_engine.store.read_top", fake)
    return calls


@pytest.mark.parametrize(
    ("ticker", "k", "message"),
    [
        (5, 3, "Parameter ticker must be a string."),
        ("ABC", True, "Parameter k must be a non-negative integer."),
        ("ABC", -1, "Parameter k must be a non-negative integer."),
        ("ABC", "3", "Parameter k must be a non-negative integer."),
        ("ABC", 2.0, "Parameter k must be a non-negative integer."),
    ],
    ids=["ticker-int", "k-bool", "k-negative", "k-string", "k-float"],
)
def test_top_anomalies_refuses_bad_params(read_top, ticker, k, message):
    """Fails if a bad ticker or k reaches the database, or the message differs."""
    with pytest.raises(QueryParamsError) as exc:
        api.top_anomalies(ticker, k)
    assert str(exc.value) == message
    assert read_top == []


def test_top_anomalies_accepts_zero_and_none(read_top):
    """Fails if k = 0 or a missing ticker is refused."""
    assert api.top_anomalies(None, 0) == []
    assert read_top == [(None, 0)]


def test_top_anomalies_maps_row_to_hit(monkeypatch):
    """Fails if the id is not a string of txn_id (even past 2**53), or amount/score stay Decimal."""
    monkeypatch.setattr("rdl_engine.store.read_top", lambda ticker, k: [ROW])
    (hit,) = api.top_anomalies("ABC", 1)
    assert hit == api.AnomalyHit(
        transaction_id=str(BIG_ID),
        ticker="ABC",
        vendor_id=7,
        vendor_name="Vendor",
        amount=12.5,
        invoice_date=datetime.date(2023, 1, 5),
        score=0.25,
        reasons=["Paid on a weekend"],
        model_version="rdl-gbdt-r1",
    )
    assert type(hit.transaction_id) is str
    assert type(hit.amount) is float
    assert type(hit.score) is float


@pytest.mark.parametrize(
    ("paid_on", "expected"),
    [(datetime.date(2023, 2, 1), datetime.date(2023, 2, 1)), (None, None)],
    ids=["paid", "unpaid"],
)
def test_top_anomalies_maps_paid_on(monkeypatch, paid_on, expected):
    """Fails if paid_on is dropped, or an unpaid row (None) breaks or gets another date."""
    monkeypatch.setattr(
        "rdl_engine.store.read_top", lambda ticker, k: [{**ROW, "paid_on": paid_on}]
    )
    (hit,) = api.top_anomalies("ABC", 1)
    assert hit.paid_on == expected


def test_api_import_does_not_load_ml_libraries():
    """Fails if importing api pulls in torch, sklearn or torch_geometric."""
    code = (
        "import sys, rdl_engine.api; "
        "print(any(m in sys.modules for m in ('torch','sklearn','torch_geometric')))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_LIMIT_SECONDS,
        check=True,
    )
    assert done.stdout.strip() == "False"


def test_train_and_score_delegates_to_train_run(monkeypatch):
    """Fails if the url is not passed on unchanged or the report is rebuilt or dropped."""
    url = "postgresql://user:" + "pass" + "word123@host/db"
    report = api.TrainReport(model_version="v1", auprc=0.5, n_train=3, n_test=2)
    seen = []

    def fake_run(db_url, *args, **kwargs):
        seen.append(db_url)
        return report

    monkeypatch.setattr("rdl_engine.train.run", fake_run)
    assert api.train_and_score(url) is report
    assert seen == [url]


def test_train_and_score_error_message_leaks_no_password(monkeypatch):
    """Fails if an error from the run is replaced by one that echoes the database URL."""
    secret = "pass" + "word123"
    url = "postgresql://user:" + secret + "@host/db"

    def fake_run(db_url, *args, **kwargs):
        raise DatabaseUnavailableError("The database is unavailable.")

    monkeypatch.setattr("rdl_engine.train.run", fake_run)
    with pytest.raises(DatabaseUnavailableError) as exc:
        api.train_and_score(url)
    assert str(exc.value) == "The database is unavailable."
    assert secret not in str(exc.value)
