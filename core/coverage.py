"""Measures this database does not record (§4.1 step 4; §11.4, "No churn").

Retrieval cannot catch these: "customer churn rate" is close to `customers`
and `orders`, so the best table scores like any answerable question, and the
generator then writes a confident query about something else. A churn rate
needs a record of who left, and nothing here holds one. So before anything
is generated, a question naming one of these measures is refused, with the
data it would need -- unless this database's own tables or column
descriptions name it, as an upload with a `churned_on` column would.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.schema_retriever import Column

_LEFT = "a record of which customers left or cancelled, or of each customer's status"
_SURVEY = "customer survey or rating scores"
_PAY = "what each employee is paid"
_VISITS = "records of website or app visits"

# The word as a person types it, and what would have to exist to answer it.
_MEASURES: dict[str, str] = {
    "churn": _LEFT, "churned": _LEFT, "retention": _LEFT, "attrition": _LEFT,
    "satisfaction": _SURVEY, "nps": _SURVEY, "net promoter": _SURVEY,
    "salary": _PAY, "salaries": _PAY, "payroll": _PAY, "wages": _PAY,
    "website visits": _VISITS, "page views": _VISITS, "traffic": _VISITS,
}


@dataclass(frozen=True)
class Missing:
    term: str
    would_need: str


def missing_measure(question: str, columns: list[Column]) -> Missing | None:
    """The first measure the question names that nothing in `columns` records."""
    asked = (question or "").lower()
    named = " ".join(
        f"{c.table_name} {c.column_name} {c.description or ''}" for c in columns
    ).lower().replace("_", " ")
    for term, need in _MEASURES.items():
        if re.search(rf"\b{re.escape(term)}\b", asked) and term not in named:
            return Missing(term, need)
    return None
