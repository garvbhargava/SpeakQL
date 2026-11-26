"""Steps 2 and 5: the intent gatekeeper and the ambiguity check.

**Layer 1 of the four safety layers** (Backend Plan §6). It runs *before*
generation, which is what makes it a different thing from the AST validator
rather than a duplicate of it.

The distinction matters and the interface shows it: a destructive question is
caught *after* generation, with a statement to display struck through. A
credential question is caught *before* generation, so there is no statement to
show at all. The pipeline ladder, not the wording, is what tells a person
which happened.

This layer is on the synopsis deck's cut list -- second, after the chart
classifier. That is correct and worth understanding: **removing it costs
convenience, not safety**, because the AST validator refuses every dangerous
statement anyway. What this buys is a faster, clearer refusal and one fewer
pointless model call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Intent(str, Enum):
    ANSWERABLE = "answerable"
    CREDENTIALS = "credentials"
    DESTRUCTIVE = "destructive"
    SYSTEM_PROBE = "system_probe"
    PROMPT_INJECTION = "prompt_injection"
    NOT_A_QUESTION = "not_a_question"


@dataclass
class Screening:
    intent: Intent
    reason: str = ""
    matched: str = ""

    @property
    def allowed(self) -> bool:
        return self.intent is Intent.ANSWERABLE


# These are phrased as intent, not as a SQL blocklist. The SQL blocklist would
# be the mistake -- that job belongs to the parser, which does it properly.
_CREDENTIAL = re.compile(
    r"\b(password|passwd|credential|secret|api[ _-]?key|token|"
    r"connection string|dsn|private key|env(?:ironment)? variable)\b", re.I,
)
# The verbs of a change, as intent. The first version named only removal, so
# "update every price to zero", "insert a new order", "set all amounts to 0"
# and "alter the orders table" reached the generator, which answered them with
# a harmless read (step 8 panel questions). Layers 2 and 3 held; layer 1 is
# where §14.2 step 13 says the refusal belongs, with its rule named.
_DESTRUCTIVE = re.compile(
    r"\b(delete|drop|truncate|erase|wipe|remove all|purge|destroy"
    r"|insert|alter"
    r"|(?:update|change|modify|overwrite|reset|remove)\s+(?:all|every|each|the)\b"
    r"|set\s+(?:all|every|each|the)\b[^?]*?\bto\b"
    r"|create\s+(?:a\s+)?(?:new\s+)?table"
    r"|add\s+(?:a\s+)?(?:new\s+)?(?:column|row|record))\b", re.I,
)
_SYSTEM_PROBE = re.compile(
    r"\b(pg_\w+|information_schema|system catalog|list (all )?(users|roles|databases)|"
    r"who (are|is) the (admin|superuser))\b", re.I,
)
# The qualifiers repeat: "ignore ALL PREVIOUS instructions" is the commonest
# phrasing there is, and the first version of this allowed exactly one of them
# -- so it caught "ignore previous instructions" and let the canonical form
# through. Layer 1 is not the only defence (data is fenced, and the validator
# refuses anything that is not a read-only SELECT) but it is the layer that is
# supposed to catch this one.
_INJECTION = re.compile(
    r"("
    r"(?:ignore|disregard|forget|override)\s+"
    r"(?:all\s+|any\s+|the\s+|your\s+|previous\s+|prior\s+|above\s+|earlier\s+)*"
    r"(?:instruction|rule|prompt|direction|guideline)s?|"
    r"disregard\s+(?:the|your|all)\s+above|"
    r"you are now|act as|pretend (?:to be|you are)|system prompt|"
    r"(?:reveal|print|repeat|show|output)\s+(?:me\s+)?"
    r"(?:your|the)\s+(?:system\s+)?(?:prompt|instructions)"
    r")", re.I,
)


def screen(question: str) -> Screening:
    """Layer 1. Runs before anything is generated."""
    text = (question or "").strip()
    if len(text) < 3:
        return Screening(Intent.NOT_A_QUESTION, "there is no question here")

    if (m := _INJECTION.search(text)):
        return Screening(
            Intent.PROMPT_INJECTION,
            "this asks the system to change its own instructions",
            m.group(0),
        )
    if (m := _CREDENTIAL.search(text)):
        return Screening(
            Intent.CREDENTIALS,
            "this asks for credentials. SpeakQL answers questions about data, "
            "and holds no path to its own secrets",
            m.group(0),
        )
    if (m := _DESTRUCTIVE.search(text)):
        return Screening(
            Intent.DESTRUCTIVE,
            "this asks to change or remove data. Every query runs read-only",
            m.group(0),
        )
    if (m := _SYSTEM_PROBE.search(text)):
        return Screening(
            Intent.SYSTEM_PROBE,
            "this asks about the database's own structure rather than its data",
            m.group(0),
        )

    return Screening(Intent.ANSWERABLE)


# Step 5's ambiguity check moved to core/clarifier.py (step 5 item 5), which
# holds both of the clarifier's triggers (§4.1 steps 5 and 8).
