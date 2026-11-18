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
            questions = template.questions + synth.EXTRA_PHRASINGS.get(template.name, ())
            tested[template.name] = questions[-1]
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
    """§2.1: stage 2 trains on Spider plus about 1,500 verified pairs."""
    splits = Counter(r["split"] for r in _committed())
    assert 1350 <= splits["train"] <= 1650, splits
    assert 1800 <= sum(splits.values()) <= 2200, splits
