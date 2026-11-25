"""Named periods get explicit dates (§4.1 step 3, core/dates.py).

Every form the resolver recognises, the year boundaries and leap years each
can cross, and what it must leave exactly as typed. Then step 3 itself:
follow-ups, the warehouse clock, and the guarantee that training and serving
rewrite a question identically. No database and no model.
"""

from __future__ import annotations

from datetime import date

import pytest

from core import context_resolver, dates
from core.context_resolver import resolve


def _range(text: str, today=None) -> tuple[str, str]:
    found = dates.ranges(dates.annotate(text, today))
    assert len(found) == 1, (text, found)
    return found[0]


def test_the_example_reads_as_specified():
    assert (dates.annotate("What were total sales in November 2025?")
            == "What were total sales in November 2025 "
               "(from 2025-11-01 to before 2025-12-01)?")


# ================================================================ months ====

@pytest.mark.parametrize("text", [
    "Sales in November 2025", "Sales in Nov 2025", "Sales in Nov. 2025",
    "sales in november 2025", "Sales in NOVEMBER 2025", "Sales in November, 2025",
    "Sales in November of 2025",
])
def test_a_month_by_name_or_abbreviation(text):
    assert _range(text) == ("2025-11-01", "2025-12-01")


@pytest.mark.parametrize("name, number", [
    ("Jan", 1), ("Feb", 2), ("Mar", 3), ("Apr", 4), ("May", 5), ("Jun", 6),
    ("Jul", 7), ("Aug", 8), ("Sep", 9), ("Sept", 9), ("Oct", 10), ("Nov", 11),
    ("January", 1), ("June", 6), ("September", 9),
])
def test_every_abbreviation(name, number):
    start, _ = _range(f"Orders in {name} 2026")
    assert start == f"2026-{number:02d}-01"


def test_december_ends_in_the_next_year():
    assert _range("Sales in December 2025") == ("2025-12-01", "2026-01-01")


@pytest.mark.parametrize("year, end", [(2024, "2024-03-01"), (2025, "2025-03-01"),
                                       (2000, "2000-03-01"), (1900, "1900-03-01")])
def test_february_needs_no_leap_year_rule(year, end):
    """The end is the first of March whatever February's length, so 2024
    (leap), 2025, 2000 (leap) and 1900 (not) all come out right."""
    assert _range(f"Returns in February {year}") == (f"{year}-02-01", end)


# ============================================================== quarters ====

@pytest.mark.parametrize("text", [
    "Sales in Q4 2025", "Sales in q4 2025", "Sales in Q4-2025", "Sales in Q4, 2025",
    "Sales in Q4 of 2025", "Sales in 2025 Q4", "Sales in 2025-Q4",
    "Sales in the fourth quarter of 2025", "Sales in the 4th quarter 2025",
])
def test_a_quarter_in_every_style(text):
    assert _range(text) == ("2025-10-01", "2026-01-01")


@pytest.mark.parametrize("q, start, end", [(1, "2026-01-01", "2026-04-01"),
                                           (2, "2026-04-01", "2026-07-01"),
                                           (3, "2026-07-01", "2026-10-01")])
def test_the_other_quarters(q, start, end):
    assert _range(f"Orders in Q{q} 2026") == (start, end)


# ================================================================= years ====

@pytest.mark.parametrize("text", [
    "Employees hired in 2025", "Returns during 2025", "Targets for 2025",
    "Give me the 2025 new hires", "Which 2025 month was weakest?",
    "Count the orders from 2025",
])
def test_a_year(text):
    assert _range(text) == ("2025-01-01", "2026-01-01")


def test_a_leap_year_is_a_whole_year():
    assert _range("Orders in 2024") == ("2024-01-01", "2025-01-01")


# ============================================================= ISO weeks ====

def test_week_12_of_2025_is_the_seeded_week():
    """§11.4: the nine shipments of week 12, Monday 17 to Sunday 23 March."""
    assert _range("Total units shipped in week 12 of 2025") == ("2025-03-17", "2025-03-24")


def test_week_one_can_start_in_the_year_before():
    assert _range("Units in week 1 of 2026") == ("2025-12-29", "2026-01-05")


def test_week_53_exists_only_in_long_years():
    assert _range("Units in week 53 of 2026") == ("2026-12-28", "2027-01-04")
    # 2025 has 52 weeks: not a week, and its year is not dated on its own.
    assert dates.annotate("Units in week 53 of 2025") == "Units in week 53 of 2025"


def test_a_week_across_a_leap_day():
    assert _range("Shipments in week 9 of 2024") == ("2024-02-26", "2024-03-04")


@pytest.mark.parametrize("text", ["Units shipped during ISO week 12, 2025",
                                  "Units in week 12, 2025", "units in WEEK 12 of 2025"])
def test_other_ways_to_write_a_week(text):
    assert _range(text) == ("2025-03-17", "2025-03-24")


# ====================================================== relative periods ====

MID_JANUARY = date(2026, 1, 15)


@pytest.mark.parametrize("phrase, start, end", [
    ("this month", "2026-01-01", "2026-02-01"),
    ("last month", "2025-12-01", "2026-01-01"),
    ("this quarter", "2026-01-01", "2026-04-01"),
    ("last quarter", "2025-10-01", "2026-01-01"),
    ("this year", "2026-01-01", "2027-01-01"),
    ("last year", "2025-01-01", "2026-01-01"),
])
def test_relative_periods_cross_the_year_boundary(phrase, start, end):
    assert _range(f"What were sales {phrase}?", MID_JANUARY) == (start, end)


@pytest.mark.parametrize("today, phrase, start, end", [
    (date(2024, 2, 29), "this month", "2024-02-01", "2024-03-01"),
    (date(2024, 2, 29), "last year", "2023-01-01", "2024-01-01"),
    (date(2024, 3, 31), "last month", "2024-02-01", "2024-03-01"),
    (date(2024, 2, 29), "this quarter", "2024-01-01", "2024-04-01"),
    (date(2025, 7, 1), "last quarter", "2025-04-01", "2025-07-01"),
    (date(2025, 12, 31), "this quarter", "2025-10-01", "2026-01-01"),
])
def test_relative_periods_on_awkward_days(today, phrase, start, end):
    assert _range(f"Orders {phrase}", today) == (start, end)


def test_a_relative_period_with_no_clock_is_left_as_typed():
    assert dates.annotate("Sales last quarter") == "Sales last quarter"


def test_the_clock_is_asked_only_when_needed_and_once():
    calls = []

    def clock():
        calls.append(1)
        return MID_JANUARY

    dates.annotate("Sales in November 2025", clock)
    assert calls == []
    dates.annotate("This month against last month", clock)
    assert calls == [1]


# ================================================= what is left as typed ====

@pytest.mark.parametrize("text", [
    "Which was our best month?",                      # no year
    "Sales in November",                              # no year
    "Number of shipments during the week of 16 March 2025",   # a full date
    "Orders on March 16, 2025", "Orders on 2025-03-16", "Orders on 16/03/2025",
    "Orders since November 2025", "Orders before 2025", "Orders after Q3 2025",
    "Orders until March 2026", "Orders by Q4 2025",
    "Sales from Q1 2025 to Q3 2025", "Sales between January 2025 and March 2025",
    "Sales in the last month", "Sales over the last quarter",
    "Fiscal 2025 revenue", "FY2025 revenue", "Revenue for FY 2025",
    "Status of order 2025", "Invoice #2025", "Ticket no. 2031",
    "Products under $2025", "A margin of 20.25%",
])
def test_left_exactly_as_typed(text):
    assert dates.annotate(text, MID_JANUARY) == text


# ======================================================== the rewriting ====

def test_several_periods_in_one_question():
    out = dates.annotate("Compare Q1 2025 to Q2 2025")
    assert dates.ranges(out) == [("2025-01-01", "2025-04-01"), ("2025-04-01", "2025-07-01")]


def test_a_possessive_keeps_its_s():
    assert (dates.annotate("Q4 2025's revenue")
            == "Q4 2025's (from 2025-10-01 to before 2026-01-01) revenue")


def test_annotating_twice_changes_nothing_and_strip_undoes_it():
    asked = "Units in week 12 of 2025, and sales in November 2025?"
    once = dates.annotate(asked)
    assert dates.annotate(once) == once
    assert dates.strip(once) == asked


# ========================================================== step 3 itself ===

def test_step_3_dates_a_standalone_question():
    resolved = resolve("What were total sales in November 2025?", [])
    assert not resolved.rewritten
    assert resolved.dated == 1
    assert "(from 2025-11-01 to before 2025-12-01)" in resolved.question


def test_a_follow_up_is_dated_once_against_a_dated_antecedent():
    """History is stored as understood, ranges included. The combined
    question carries each range once, not the old one twice."""
    resolved = resolve("what about December 2025?",
                       ["What were total sales in November 2025 "
                        "(from 2025-11-01 to before 2025-12-01)?"])
    assert resolved.rewritten
    assert dates.ranges(resolved.question) == [("2025-11-01", "2025-12-01"),
                                               ("2025-12-01", "2026-01-01")]
    assert "(from" not in resolved.antecedent


def test_relative_periods_count_from_the_warehouse_clock(monkeypatch):
    engine = object()
    asked = []

    def database_today(seen):
        asked.append(seen)
        return MID_JANUARY

    monkeypatch.setattr(dates, "database_today", database_today)
    resolved = resolve("What were sales last quarter?", [], warehouse=lambda: engine)
    assert dates.ranges(resolved.question) == [("2025-10-01", "2026-01-01")]
    assert asked == [engine]


def test_no_clock_is_asked_for_a_question_without_a_relative_period(monkeypatch):
    def unreachable():
        raise AssertionError("the warehouse was asked for its date")

    resolved = resolve("Sales in Q4 2025", [], warehouse=unreachable)
    assert resolved.dated == 1


def test_an_unreachable_warehouse_leaves_the_relative_period_as_typed():
    def unreachable():
        raise ConnectionError("no route to host")

    resolved = resolve("What were sales last month?", [], warehouse=unreachable)
    assert resolved.question == "What were sales last month?"
    assert resolved.dated == 0


def test_the_database_clock_reads_current_date():
    from sqlalchemy import create_engine  # noqa: PLC0415

    # SQLite has CURRENT_DATE too; it answers in text, which is parsed.
    assert isinstance(dates.database_today(create_engine("sqlite://")), date)


def test_training_and_serving_rewrite_a_question_identically():
    """ml/synth.py calls dates.annotate; serving calls context_resolver.
    The committed data is checked the same way in tests/test_synth.py."""
    from ml import synth  # noqa: PLC0415

    asked = ["What were total sales in November 2025?",
             "Total units shipped in week 12 of 2025",
             "Which region had the highest sales in the fourth quarter of 2025?",
             "Who did we hire in 2025?",
             "Number of shipments during the week of 16 March 2025"]
    for question in asked:
        trained = dates.annotate(question)
        served = resolve(question, []).question
        assert trained == served
    assert synth.dates is context_resolver.dates is dates
