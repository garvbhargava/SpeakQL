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
_AMBIGUOUS_TERMS: dict[str, list[tuple[str, str, str | None]]] = {
    # (label, definition, the measure as a question names it). A question that
    # already names one of the measures has chosen; one that does not is
    # asked, and the chosen measure is written into it as "... by growth?",
    # the way the model was trained to read it (step 8).
    "best": [
        ("Highest revenue", "SUM of amount", "revenue"),
        ("Fastest growth", "change month over month", "growth"),
        ("Best margin", "(amount - cost) / amount", "margin"),
    ],
    "top": [
        ("By value", "ordered by the measure", None),
        ("By volume", "ordered by count", None),
    ],
    "performance": [
        ("Revenue", "SUM of amount", "revenue"),
        ("Volume", "COUNT of orders", "volume"),
        ("Margin", "(amount - cost) / amount", "margin"),
    ],
    "recent": [
        ("Last 7 days", "rolling week", None),
        ("Last 30 days", "rolling month", None),
        ("This calendar month", "month to date", None),
    ],
}

# Words that name a measure already, so there is nothing left to ask.
_NAMED = {"revenue": ("revenue", "sales", "sold"), "growth": ("growth", "grew", "increase", "rise"),
          "margin": ("margin", "margins", "profit", "profitable"), "volume": ("volume", "count")}


def check_ambiguity(question: str) -> Ambiguity:
    """Ask back once, rather than guess and be confidently wrong.

    One round, then it commits: a question still ambiguous after one
    clarification gets the best-guess answer with its assumption stated. One
    clarification is good service; three is a broken interface.
    """
    words = set(re.findall(r"[a-z]+", (question or "").lower()))
    for term, options in _AMBIGUOUS_TERMS.items():
        if term in words:
            measures = [by for _, _, by in options if by]
            if any(words & set(_NAMED[m]) for m in measures):
                return Ambiguity(ambiguous=False)
            return Ambiguity(
                ambiguous=True,
                term=term,
                options=[{"label": label, "definition": how, **({"by": by} if by else {})}
                         for label, how, by in options],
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


def resolved(question: str, choice: dict) -> str:
    """The question as it reads once a reading is chosen. With a measure:
    "Which was our best month by growth?". Without one, the reading is
    stated after it, as before."""
    if choice.get("by"):
        return f"{question.strip().rstrip('?').rstrip()} by {choice['by']}?"
    return f"{question} (interpreting as: {choice['label']}, {choice['definition']})"
