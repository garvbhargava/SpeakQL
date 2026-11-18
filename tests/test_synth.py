"""The synthetic pairs keep step 2's rules (§11.4, §14.1, §15 phase 0).

Checked twice: on the builder, with every statement treated as verified, and
on the committed files in ml/data/synth, which are what training reads. No
database: verification itself (does each statement run and answer something)
is ml/synth.py's job when it writes the files.

    the eight suggested questions of §11.4 appear in no split
    a held-out shape is in test only, and no trained shape has its SQL skeleton
    a template's test wording is never trained on
    each question has one SQL
    every training table is one of the 18, and all 18 are trained
    every gold SQL passes the read validator
    no question mentions churn, a cancellation or Harbor
    the demo's questions are trained, not parked in dev
    every thin shape, and each count-versus-sum shape, has at least 12 pairs
    every month and quarter is trained about equally often
    "the most orders" and "the highest order value" are both trained, and
        so are "the most shipments" and "the most units"
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from core.validator import Permitted, validate
from ml import synth
from scripts.seed_warehouse import TABLES

DATA = Path(__file__).resolve().parent.parent / "ml" / "data" / "synth"
PERMITTED = Permitted(tables=frozenset(f"public.{table}" for table in TABLES))
HELD_OUT = {t.name for t in synth.TEMPLATES if t.holdout}


@pytest.fixture(scope="module")
def built() -> list[synth.Pair]:
    return synth.build()


def _committed() -> list[dict]:
    rows = []
    for split in ("train", "dev", "test"):
        path = DATA / f"{split}.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            rows.append({**json.loads(line), "split": split})
    return rows


def _both(built) -> list[dict]:
    return [{"question": p.question, "sql": p.sql, "tables": p.tables,
             "template": p.template, "split": p.split} for p in built] + _committed()


def test_the_builder_passes_its_own_check(built):
    synth.check(built)


def test_no_suggested_question_is_in_any_split(built):
    suggested = {synth.normalise(q) for q in synth.SUGGESTED}
    for row in _both(built):
        assert synth.normalise(row["question"]) not in suggested, row


def test_held_out_shapes_are_tested_and_never_trained(built):
    trained = [r for r in _both(built) if r["split"] in ("train", "dev")]
    assert not [r for r in trained if r["template"] in HELD_OUT]
    shapes = {synth.skeleton(r["sql"]) for r in trained}
    for row in _both(built):
        if row["template"] in HELD_OUT:
            assert row["split"] == "test"
            assert synth.skeleton(row["sql"]) not in shapes, row["template"]


def test_a_test_wording_is_never_trained(built):
    tested = {}
    for template in synth.TEMPLATES:
        if not template.holdout:
            tested[template.name] = synth.wordings(template)[-1]
    for pair in built:
        if pair.split in ("train", "dev"):
            wording = tested[pair.template]
            if "{" not in wording:
                assert pair.question != wording, pair
            else:
                prefix = wording.split("{", 1)[0]
                assert not (prefix and pair.question.startswith(prefix)
                            and pair.question.endswith(wording.rsplit("}", 1)[-1])
                            and wording.count("{") == 1), pair


def test_each_question_has_one_sql(built):
    for rows in (built, _committed()):
        answers: dict[str, set] = {}
        for row in rows:
            question = row.question if isinstance(row, synth.Pair) else row["question"]
            sql = row.sql if isinstance(row, synth.Pair) else row["sql"]
            answers.setdefault(synth.normalise(question), set()).add(sql)
        assert all(len(sqls) == 1 for sqls in answers.values())


def test_every_table_is_one_of_the_18_and_all_are_trained(built):
    for row in _both(built):
        assert set(row["tables"]) <= set(TABLES), row
    trained = {t for r in _committed() if r["split"] == "train" for t in r["tables"]}
    assert trained == set(TABLES)


def test_every_gold_sql_passes_the_validator(built):
    for sql in {row["sql"] for row in _both(built)}:
        verdict = validate(sql, PERMITTED)
        assert verdict.allowed, (sql, verdict.reason)


def test_no_question_mentions_churn_cancellations_or_harbor(built):
    for row in _both(built):
        lowered = row["question"].lower()
        assert not any(word in lowered for word in synth.FORBIDDEN_WORDS), row


def test_the_demo_questions_are_trained():
    trained = {synth.normalise(r["question"]) for r in _committed() if r["split"] == "train"}
    for question in synth.DEMO_QUESTIONS:
        assert synth.normalise(question) in trained, question


def test_shapes_are_balanced_within_the_budget():
    per_shape = Counter(r["template"] for r in _committed() if r["split"] in ("train", "dev"))
    assert max(per_shape.values()) <= synth.TRAIN_BUDGET


def test_about_1500_training_pairs_and_2000_in_all():
    """§2.1: stage 2 trains on Spider plus about 1,500 verified pairs. The
    second run's thin-shape wordings and contrast shapes (step 2) took it
    past 1,650, so the upper bounds moved; the lower ones did not."""
    splits = Counter(r["split"] for r in _committed())
    assert 1350 <= splits["train"] <= 1800, splits
    assert 1800 <= sum(splits.values()) <= 2400, splits


def test_adding_wordings_never_changes_the_test_wording():
    """MORE_PHRASINGS goes in before the last wording, which only the test
    split asks: the held-out phrasings stay exactly what they were."""
    for template in synth.TEMPLATES:
        base = template.questions + synth.EXTRA_PHRASINGS.get(template.name, ())
        assert synth.wordings(template)[-1] == base[-1], template.name


def test_the_thin_shapes_and_the_contrasts_have_at_least_12_pairs():
    """Step 2, second run: a shape with no slots gets one pair per wording,
    and the 6 or 7 the thin shapes had was too few. Every shape given more
    wordings, and both new contrast shapes, now have at least 12."""
    widened = set(synth.MORE_PHRASINGS) | {"top_customer_by_value",
                                           "top_carrier_by_shipments"}
    per_shape = Counter(r["template"] for r in _committed())
    short = {name: per_shape[name] for name in widened if per_shape[name] < 12}
    assert not short, short


def test_every_month_and_quarter_is_trained_about_equally():
    """October to December and Q4 exist in one year of the seed, the rest in
    two; drawn by combination they were trained half as often, and the first
    18-table model wrote September for November."""
    import re  # noqa: PLC0415

    names = list(synth._MONTH) + ["Q1", "Q2", "Q3", "Q4"]  # noqa: SLF001
    ordinal = {"Q1": "first", "Q2": "second", "Q3": "third", "Q4": "fourth"}
    counts = Counter()
    for row in _committed():
        if row["split"] != "train":
            continue
        for name in names:
            pattern = (rf"\b{name}\b" if name in synth._MONTH  # noqa: SLF001
                       else rf"\b{name}\b|\b{ordinal[name]} quarter\b")
            if re.search(pattern, row["question"]):
                counts[name] += 1
    months = [counts[m] for m in synth._MONTH]  # noqa: SLF001
    quarters = [counts[q] for q in ("Q1", "Q2", "Q3", "Q4")]
    assert min(months) >= 0.6 * max(months), counts
    assert min(quarters) >= 0.6 * max(quarters), counts


def test_counting_and_summing_shapes_are_trained_side_by_side():
    trained = {r["template"] for r in _committed() if r["split"] == "train"}
    assert {"customer_with_most_orders", "top_customer_by_value",
            "top_carrier_by_shipments", "units_by_carrier"} <= trained
