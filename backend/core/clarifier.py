"""The clarifier: ask back once, rather than guess (§4.1 steps 5 and 8, §5.2).

Two triggers, one module:

    step 5, the retrieval trigger   the question has 2-4 defensible readings
                                    that give different answers ("best" month:
                                    by revenue, growth or margin) -- ask back
                                    before anything is generated
    step 8, the confidence trigger  CodeT5's confidence sits in the uncertain
                                    band (CONFIDENCE_LOW <= c < CONFIDENCE_HIGH),
                                    no clarification has been asked in this
                                    turn, and there are 2-4 readings -- ask back
                                    instead of handing the question to Gemma

One round only (CLARIFY_MAX_ROUNDS = 1): a choice resumes the turn at step 6
and the answer commits. The readings come from the list of terms below
(decision D17), not from retrieval scores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MIN_READINGS, MAX_READINGS = 2, 4


@dataclass
class Ambiguity:
    ambiguous: bool
    term: str = ""
    options: list[dict] = field(default_factory=list)
    note: str = ""


# Words that are defensible in several ways, where guessing produces a
# confidently wrong answer rather than a slightly wrong one.
_AMBIGUOUS_TERMS: dict[str, list[tuple[str, str]]] = {
    "best": [
        ("Highest revenue", "SUM of amount"),
        ("Fastest growth", "change month over month"),
        ("Best margin", "(amount - cost) / amount"),
    ],
    "top": [
        ("By value", "ordered by the measure"),
        ("By volume", "ordered by count"),
    ],
    "performance": [
        ("Revenue", "SUM of amount"),
        ("Volume", "COUNT of orders"),
        ("Margin", "(amount - cost) / amount"),
    ],
    "recent": [
        ("Last 7 days", "rolling week"),
        ("Last 30 days", "rolling month"),
        ("This calendar month", "month to date"),
    ],
}


def check_ambiguity(question: str) -> Ambiguity:
    """Ask back once, rather than guess and be confidently wrong.

    One round, then it commits: a question still ambiguous after one
    clarification gets the best-guess answer with its assumption stated. One
    clarification is good service; three is a broken interface.
    """
    words = set(re.findall(r"[a-z]+", (question or "").lower()))
    for term, options in _AMBIGUOUS_TERMS.items():
        if term in words:
            return Ambiguity(
                ambiguous=True,
                term=term,
                options=[{"label": label, "definition": how} for label, how in options],
                note=(
                    f'"{term}" has several defensible readings here, and they '
                    "give different answers. Rather than guess and be "
                    "confidently wrong, pick one."
                ),
            )
    return Ambiguity(ambiguous=False)


def readings(question: str) -> list[dict]:
    """The question's 2-4 readings, or [] when it has one."""
    found = check_ambiguity(question)
    if found.ambiguous and MIN_READINGS <= len(found.options) <= MAX_READINGS:
        return found.options
    return []
