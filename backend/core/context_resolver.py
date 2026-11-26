"""Step 3: make a follow-up self-contained (Backend Plan §11.1).

    "now break that down by region"

means nothing on its own. This rewrites it into a question that does, using
the thread's history -- so every later step, including the validator, sees one
complete question and never has to reason about conversational state.

**Bounded on purpose.** Only the last few turns are considered, and only the
question text. A resolver with unlimited memory produces answers nobody can
trace back to what they asked, and a long history is a long prompt.

When there is no antecedent, step 3 is **skipped** rather than guessed at, and
the pipeline ladder says so: "no antecedent". A resolver that invented context
would be the worst kind of wrong -- plausible.

**Dates.** Every question, follow-up or not, leaves step 3 with an explicit
range after each period it names (core/dates.py): "in November 2025" becomes
"in November 2025 (from 2025-11-01 to before 2025-12-01)". CodeT5, Gemma and
the stored resolved question all see the same dates, and training applies the
same function (ml/synth.py). "This month" and "last quarter" are counted from
the warehouse's own CURRENT_DATE, asked only when a question needs it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable

from core import dates

log = logging.getLogger("speakql.context")

MAX_HISTORY = 3


@dataclass
class Resolved:
    question: str
    rewritten: bool
    antecedent: str | None = None
    note: str = ""
    dated: int = 0          # periods given an explicit range (core/dates.py)


# Openings that cannot stand alone. A question starting with one of these is
# continuing something.
_CONTINUATION = re.compile(
    r"^\s*(now|then|and|also|what about|how about|ok(?:ay)?[, ]|"
    r"break (that|it) down|same (for|but)|instead|just|only)\b", re.I,
)

# Pronouns with no referent in the sentence itself.
_DANGLING = re.compile(r"\b(that|those|it|them|these|this one)\b", re.I)

# Just the conjunctions, for _combine -- see the comment there.
_CONJUNCTION = re.compile(r"^\s*(now|then|and|also|ok(?:ay)?)\b[, ]*", re.I)


def resolve(question: str, history: list[str], *,
            today: dates.Clock = None,
            warehouse: Callable[[], object] | None = None) -> Resolved:
    """Rewrite a follow-up into a self-contained question, with dates.

    `history` is the person's own recent questions in this thread, newest
    last. It is never another person's -- threads are scoped by person in
    object_access.py.

    `warehouse` returns the engine of the database being asked; its
    CURRENT_DATE is "today" for relative periods. `today` overrides it (tests,
    training). With neither, relative periods stay as typed.
    """
    text = (question or "").strip()
    if not text:
        return Resolved(text, False, note="empty question")
    clock = today if today is not None else _database_clock(warehouse)

    needs_context = bool(_CONTINUATION.match(text)) or bool(_DANGLING.search(text))
    if not needs_context:
        return _dated(Resolved(text, False, note="the question stands alone"), clock)

    # An earlier turn is stored as it was understood, ranges included; the
    # combined question gets its ranges afresh, once each.
    recent = [dates.strip(h).strip() for h in history[-MAX_HISTORY:] if h and h.strip()]
    if not recent:
        # Nothing to resolve against. Skip the step and say so, rather than
        # inventing an antecedent.
        return _dated(Resolved(text, False, note="no antecedent"), clock)

    antecedent = recent[-1]
    rewritten = _combine(antecedent, text)

    return _dated(Resolved(
        question=rewritten,
        rewritten=True,
        antecedent=antecedent,
        note=f'resolved against "{_shorten(antecedent)}"',
    ), clock)


def _dated(resolved: Resolved, clock: dates.Clock) -> Resolved:
    annotated = dates.annotate(resolved.question, clock)
    added = len(dates.ranges(annotated)) - len(dates.ranges(resolved.question))
    if added:
        resolved.question = annotated
        resolved.dated = added
        resolved.note += f"; {added} period{'s' if added > 1 else ''} given dates"
    return resolved


def _database_clock(warehouse: Callable[[], object] | None) -> dates.Clock:
    if warehouse is None:
        return None

    def today():
        try:
            return dates.database_today(warehouse())
        except Exception as exc:  # noqa: BLE001 - an unreachable clock is not an error here
            # The question goes on with its relative period as typed; step 9
            # reports an unreachable warehouse in its own words.
            log.warning("relative period left as typed: no database clock (%s)", exc)
            return None

    return today


def _combine(antecedent: str, follow_up: str) -> str:
    """Produce one sentence that carries the subject of the first question.

    Deliberately literal. A model could phrase this better, but this step runs
    before generation on every follow-up, and a rewrite nobody can predict is
    a rewrite nobody can debug -- the answer would be traceable to a question
    the person never asked.
    """
    subject = _strip_lead(antecedent).rstrip("?.")
    # Strip only the leading conjunction here, not the whole continuation
    # phrase: "what about" and "break that down by" are the patterns matched
    # below, so removing them first would leave nothing to match.
    tail = _CONJUNCTION.sub("", follow_up or "").strip(" ,").rstrip("?.")

    if (m := re.match(r"^\s*break\s+(?:that|it)\s+down\s+by\s+(.+)$", tail, re.I)):
        return f"{subject}, broken down by {m.group(1).strip()}"

    if (m := re.match(r"^\s*(?:what|how)\s+about\s+(.+)$", tail, re.I)):
        return f"{subject}, for {m.group(1).strip()}"

    if (m := re.match(r"^\s*(?:same|but)\s+(?:for|in)\s+(.+)$", tail, re.I)):
        return f"{subject}, for {m.group(1).strip()}"

    # General case: state the original subject, then the modifier.
    cleaned = _DANGLING.sub("", tail).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return f"{subject}, {cleaned}" if cleaned else subject


def _strip_lead(text: str) -> str:
    return _CONTINUATION.sub("", text or "").strip(" ,")


def _shorten(text: str, limit: int = 48) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
