"""Named periods in a question, given explicit dates (§4.1 step 3).

    What were total sales in November 2025?
    What were total sales in November 2025 (from 2025-11-01 to before 2025-12-01)?

The person's words stay; the range is added after the period, start inclusive
and end exclusive, so a month never needs its last day and a leap year never
needs a rule. CodeT5 copies a date it can see far more reliably than it works
one out from a month's name: the second 18-table model wrote a quarter for 45
of 54 month questions (step 2, second run).

One resolver, used twice: context_resolver.py applies it to every question at
serving, and ml/synth.py to every training question, so what the model is
trained on and what it is asked can never differ.

Recognised, each with a year:

    months and their abbreviations   November 2025, Nov 2025, Sept. 2025
    quarters                         Q4 2025, 2025 Q4, the fourth quarter of 2025
    years                            in 2025, during 2025, the 2025 targets
    ISO weeks                        week 12 of 2025, ISO week 12, 2025
    relative periods                 this/last month, quarter or year

Relative periods are counted from the database's CURRENT_DATE, the clock the
seed and the SQL use. With no clock, they stay as typed.

Anything else is left exactly as typed. That includes a full date ("16 March
2025"), a period used as a bound ("since 2025", "before Q3 2025", "from Q1
2025 to Q3 2025", "between January and March 2025"), "the last month" (it may
mean the last thirty days), a fiscal year, and a number that is an id ("order
2025"). A range added where the person meant something else would be a
confident wrong answer; a period left alone is only as hard as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Union

Clock = Union[date, Callable[[], Union[date, None]], None]

_YEAR = r"(?:19|20)\d{2}"

_MONTH_NUMBER = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
# Longest first, so "march" is never read as "mar" followed by "ch".
_MONTHS = "|".join(sorted(_MONTH_NUMBER, key=len, reverse=True))
_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4,
            "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}

_FLAGS = re.IGNORECASE

_WEEK = re.compile(rf"\b(?:ISO\s+)?week\s+(?P<week>\d{{1,2}})(?:\s+of|,)?\s+(?P<year>{_YEAR})\b",
                   _FLAGS)
_QUARTER = re.compile(
    rf"\bQ(?P<q>[1-4])(?:\s+of|,|\s*-)?\s*(?P<year>{_YEAR})\b"
    rf"|\b(?P<year2>{_YEAR})\s*-?\s*Q(?P<q2>[1-4])\b"
    rf"|\b(?P<ord>{'|'.join(_ORDINAL)})\s+quarter(?:\s+of|,)?\s+(?P<year3>{_YEAR})\b",
    _FLAGS)
_MONTH = re.compile(rf"\b(?P<month>{_MONTHS})\b\.?(?:,|\s+of)?\s+(?P<year>{_YEAR})\b", _FLAGS)
_RELATIVE = re.compile(r"\b(?P<which>this|last)\s+(?P<unit>month|quarter|year)\b", _FLAGS)
_BARE_YEAR = re.compile(rf"(?<![\w$£€₹#/.:'-])(?P<year>{_YEAR})(?![\w/:#%-]|\.\d)", _FLAGS)

# Spans nothing inside of which is a period: full dates, and ranges this
# module already wrote.
_ANNOTATION = re.compile(r"\s*\(from (\d{4}-\d{2}-\d{2}) to before (\d{4}-\d{2}-\d{2})\)")
_PROTECTED = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\b\.?,?\s+{_YEAR}\b"
    rf"|\b(?:{_MONTHS})\b\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+{_YEAR}\b"
    rf"|\b{_YEAR}-\d{{1,2}}-\d{{1,2}}\b"
    r"|\b\d{1,2}/\d{1,2}/\d{2,4}\b"
    r"|\(from \d{4}-\d{2}-\d{2} to before \d{4}-\d{2}-\d{2}\)",
    _FLAGS)

# What comes just before a period that makes it a bound, a fiscal year or an
# id rather than the period asked about.
_BOUND_BEFORE = re.compile(
    r"\b(?:since|before|after|until|till|through|thru|by|as\s+of|prior\s+to|up\s+to"
    r"|earlier\s+than|later\s+than|between|fiscal(?:\s+year)?|fy)\s+$"
    r"|\bfrom\b[^()]{0,40}\b(?:to|until|till|through|thru)\s+$"
    r"|\bbetween\b[^()]{0,40}\band\s+$",
    _FLAGS)
_RANGE_AFTER = re.compile(r"^\s*(?:to|until|till|through|thru|-|–)\s", _FLAGS)
_FROM_BEFORE = re.compile(r"\bfrom\s+$", _FLAGS)
_ID_BEFORE = re.compile(
    r"(?:\b(?:order|invoice|ticket|shipment|return|payment|po|id|number|no\.?|sku"
    r"|item|line|row|version)\s+|#\s*)$", _FLAGS)
_THE_BEFORE = re.compile(r"\bthe\s+$", _FLAGS)
_POSSESSIVE = re.compile(r"^(?:'s|’s)")


@dataclass(frozen=True)
class Period:
    start: date
    end: date            # exclusive: the first day after the period

    def annotation(self) -> str:
        return f"(from {self.start.isoformat()} to before {self.end.isoformat()})"


def month(year: int, number: int) -> Period:
    end = date(year + 1, 1, 1) if number == 12 else date(year, number + 1, 1)
    return Period(date(year, number, 1), end)


def quarter(year: int, number: int) -> Period:
    first = 3 * number - 2
    end = date(year + 1, 1, 1) if number == 4 else date(year, first + 3, 1)
    return Period(date(year, first, 1), end)


def year(number: int) -> Period:
    return Period(date(number, 1, 1), date(number + 1, 1, 1))


def iso_week(year_number: int, week: int) -> Period | None:
    """Monday to the next Monday, as PostgreSQL's EXTRACT(WEEK ...) counts
    weeks. None for a week the year does not have (week 53 of 2025)."""
    try:
        monday = date.fromisocalendar(year_number, week, 1)
    except ValueError:
        return None
    return Period(monday, date.fromordinal(monday.toordinal() + 7))


def relative(which: str, unit: str, today: date) -> Period:
    which, unit = which.lower(), unit.lower()
    if unit == "year":
        return year(today.year - (which == "last"))
    if unit == "quarter":
        number = (today.month - 1) // 3 + 1
        if which == "last":
            return quarter(today.year - 1, 4) if number == 1 else quarter(today.year, number - 1)
        return quarter(today.year, number)
    if which == "last":
        return month(today.year - 1, 12) if today.month == 1 else month(today.year, today.month - 1)
    return month(today.year, today.month)


@dataclass(frozen=True)
class _Found:
    start: int
    end: int
    kind: str
    match: re.Match


def _candidates(text: str) -> list[_Found]:
    protected = [(m.start(), m.end()) for m in _PROTECTED.finditer(text)]
    found = []
    for kind, pattern in (("week", _WEEK), ("quarter", _QUARTER), ("month", _MONTH),
                          ("relative", _RELATIVE), ("year", _BARE_YEAR)):
        for m in pattern.finditer(text):
            if kind == "week" and iso_week(int(m["year"]), int(m["week"])) is None:
                protected.append((m.start(), m.end()))   # not a week: the year stays too
                continue
            found.append(_Found(m.start(), m.end(), kind, m))
    found = [f for f in found
             if not any(f.start < end and start < f.end for start, end in protected)]
    # Earliest first, then longest: "November 2025" wins over its own "2025".
    found.sort(key=lambda f: (f.start, -(f.end - f.start)))
    kept: list[_Found] = []
    for f in found:
        if not kept or f.start >= kept[-1].end:
            kept.append(f)
    return kept


def _period(found: _Found, clock: "_LazyClock") -> Period | None:
    m = found.match
    if found.kind == "week":
        return iso_week(int(m["year"]), int(m["week"]))
    if found.kind == "quarter":
        if m["q"]:
            return quarter(int(m["year"]), int(m["q"]))
        if m["q2"]:
            return quarter(int(m["year2"]), int(m["q2"]))
        return quarter(int(m["year3"]), _ORDINAL[m["ord"].lower()])
    if found.kind == "month":
        return month(int(m["year"]), _MONTH_NUMBER[m["month"].lower()])
    if found.kind == "year":
        return year(int(m["year"]))
    today = clock()
    return relative(m["which"], m["unit"], today) if today else None


def _left_alone(text: str, found: _Found) -> bool:
    before, after = text[:found.start], text[found.end:]
    if _BOUND_BEFORE.search(before):
        return True
    if _FROM_BEFORE.search(before) and _RANGE_AFTER.match(after):
        return True                                   # the start of "from X to Y"
    if found.kind == "year" and _ID_BEFORE.search(before):
        return True
    if found.kind == "relative" and _THE_BEFORE.search(before):
        return True                                   # "the last month": 30 days?
    return False


class _LazyClock:
    """Asks for today at most once, and only when a relative period needs it:
    most questions never cost a database round trip."""

    def __init__(self, today: Clock):
        self._source, self._asked, self._value = today, False, None

    def __call__(self) -> date | None:
        if not self._asked:
            self._asked = True
            self._value = self._source() if callable(self._source) else self._source
        return self._value


def periods(text: str, today: Clock = None) -> list[tuple[str, Period]]:
    """Each period the resolver would date, as (the words, the range)."""
    clock = _LazyClock(today)
    out = []
    for found in _candidates(text):
        if _left_alone(text, found):
            continue
        period = _period(found, clock)
        if period is not None:
            out.append((found.match.group(0), period))
    return out


def annotate(text: str, today: Clock = None) -> str:
    """The question with an explicit range after every period it names.

    `today` is a date, or a function returning one (called at most once, and
    only for "this month", "last quarter" and the like). Idempotent: a period
    that already carries its range is not given a second one.
    """
    clock = _LazyClock(today)
    pieces, cursor = [], 0
    for found in _candidates(text):
        if _left_alone(text, found):
            continue
        period = _period(found, clock)
        if period is None:
            continue
        end = found.end
        if (possessive := _POSSESSIVE.match(text[end:])):
            end += possessive.end()
        if _ANNOTATION.match(text[end:]):
            continue                                  # already dated
        pieces.append(text[cursor:end])
        pieces.append(" " + period.annotation())
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def ranges(text: str) -> list[tuple[str, str]]:
    """Every range this module wrote into the text, as (start, end) strings."""
    return _ANNOTATION.findall(text)


def strip(text: str) -> str:
    """The question as the person typed it: every range this module added,
    removed."""
    return _ANNOTATION.sub("", text)


def database_today(engine) -> date:
    """The warehouse's CURRENT_DATE: the day the seed was cut at and the day
    the generated SQL's own CURRENT_DATE means."""
    from sqlalchemy import text  # noqa: PLC0415 - core stays importable without a driver

    with engine.connect() as conn:
        value = conn.execute(text("SELECT CURRENT_DATE")).scalar_one()
    return value if isinstance(value, date) else date.fromisoformat(str(value))
