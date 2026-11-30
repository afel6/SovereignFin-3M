"""JSON schemas of the two LLM replies: the routing Plan and the answer Draft."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_ROUTES = 4
MAX_COMPANIES = 5
MAX_COMPANY_CHARS = 80
MIN_LIMIT = 1
MAX_LIMIT = 50
DEFAULT_LIMIT = 10
MAX_MIN_DAYS_LATE = 365
MAX_DRAFT_CHARS = 2000

Route = Literal["rag", "sql", "anomaly", "kg"]
QueryName = Literal[
    "company_overview", "vendor_payments", "late_payments", "top_transactions", "anomaly_summary"
]


class Plan(BaseModel):
    """How to answer a question: tools, companies as written, and typed query settings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    routes: Annotated[list[Route], Field(max_length=MAX_ROUTES)]
    companies: Annotated[
        list[Annotated[str, StringConstraints(max_length=MAX_COMPANY_CHARS)]],
        Field(max_length=MAX_COMPANIES),
    ]
    harmful: bool
    sql_query: QueryName | None = None
    start_date: date | None = None
    end_date: date | None = None
    limit: Annotated[int, Field(ge=MIN_LIMIT, le=MAX_LIMIT)] = DEFAULT_LIMIT
    min_days_late: Annotated[int, Field(ge=0, le=MAX_MIN_DAYS_LATE)] | None = None


class Draft(BaseModel):
    """A cited answer, or not_found when the evidence does not answer the question."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["answered", "not_found"]
    answer: Annotated[str, Field(max_length=MAX_DRAFT_CHARS)]
