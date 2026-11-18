"""The training and evaluation machinery, without a model or a database.

    recall@k is §12.2's share of needed tables; strict_recall@k is all of them
    the valid-query rate counts what runs, and a refused statement is not run
    a folder swap interrupted at any moment leaves one complete folder
    warehouse inputs look like what the API sends: gold tables always, 3 to
    11 tables, nullability as the registry has it
    a Spider row keeps its own schema in the stage-2 mix
    a resume is refused when the data or the settings changed
    no retriever batch holds the same table text twice
"""

from __future__ import annotations

import random
from argparse import Namespace
from pathlib import Path

from core.schema_retriever import Column
from core.validator import Permitted
from db.introspect import _describe
from ml import generator_eval, retriever_eval
from ml.generator_train import build_examples, fingerprint
from ml.paths import replace_folder, settle_folder
from ml.retriever_train import batches_without_duplicates
from ml.serialize import WAREHOUSE_TABLES, warehouse_schema_context
from scripts.seed_warehouse import ADDED_COLUMNS, FOREIGN_KEYS, TABLES

NULLABLE = set(ADDED_COLUMNS) | {("shipments", "order_id"), ("shipments", "units"),
                                 ("support_tickets", "closed_on")}


def _warehouse() -> list[Column]:
    references = {(t, c): f"public.{rt}.{rc}" for t, c, rt, rc in FOREIGN_KEYS}
    return [
        Column("public", table, column, "text",
               _describe(table, column, is_key=(i == 0),
                         references_to=references.get((table, column))),
               references_to=references.get((table, column)),
               is_nullable=(table, column) in NULLABLE)
        for table, columns in TABLES.items() for i, column in enumerate(columns)
    ]


# ================================================================ recall ====

def test_recall_is_the_share_and_strict_recall_is_all_of_them():
    cases = [{"gold": ["orders", "customers"]}, {"gold": ["shipments"]}]
    rankings = [["orders", "regions", "customers"], ["regions", "shipments"]]
    scores = retriever_eval.recall_at_k(rankings, cases)
    assert scores["recall@1"] == round(1 / 3, 4)        # orders of 3 needed
    assert scores["strict_recall@1"] == 0.0
    assert scores["recall@3"] == 1.0
    assert scores["strict_recall@3"] == 1.0
    assert scores["n"] == 2


# ========================================================= valid queries ====

class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchmany(self, n):
        return self.rows[:n]


class _Connection:
    """Gold and predicted statements by text; anything else fails."""

    def __init__(self, answers: dict[str, list]):
        self.answers = answers
        self.ran: list[str] = []

    def execute(self, statement):
        sql = str(statement)
        self.ran.append(sql)
        if sql not in self.answers:
            raise RuntimeError("column does not exist")
        return _Result(self.answers[sql])

    def rollback(self):
        pass


def test_a_refused_statement_is_not_run_and_not_valid():
    conn = _Connection({"SELECT 1": [(1,)]})
    assert generator_eval.same_result(conn, "SELECT 1", "DELETE FROM orders",
                                      run=False) == (False, False)
    assert conn.ran == ["SELECT 1"]


def test_a_statement_that_runs_is_valid_even_when_wrong():
    conn = _Connection({"SELECT 1": [(1,)], "SELECT 2": [(2,)]})
    assert generator_eval.same_result(conn, "SELECT 1", "SELECT 2") == (False, True)
    assert generator_eval.same_result(conn, "SELECT 1", "SELECT 1") == (True, True)
    assert generator_eval.same_result(conn, "SELECT 1", "SELECT nope") == (False, False)
    assert generator_eval.same_result(conn, "SELECT gold", "SELECT 1") == (None, False)


def test_evaluate_counts_valid_queries_per_slice():
    rows = [
        {"question": "a", "sql": "SELECT region_name FROM regions", "kind": "new phrasing",
         "_schema": None},
        {"question": "b", "sql": "SELECT region_name FROM regions", "kind": "new shape",
         "_schema": None},
    ]
    conn = _Connection({"SELECT region_name FROM regions": [("West",)],
                        "SELECT name FROM customers": [("Aster Retail",)]})
    answers = {"a": "SELECT region_name FROM regions", "b": "SELECT name FROM customers"}
    result = generator_eval.evaluate(
        rows, lambda q, s: answers[q], "test", conn,
        Permitted(frozenset({"public.regions", "public.customers"})))
    assert (result["execution"], result["valid"]) == (1, 2)
    assert result["by_kind"]["new shape"]["valid_pct"] == 100.0
    assert result["by_kind"]["new shape"]["execution_pct"] == 0.0


# ======================================================= atomic folders ====

def _write(text: str):
    def write(folder: Path) -> None:
        (folder / "model.txt").write_text(text, encoding="utf-8")
    return write


def test_a_folder_is_replaced_whole(tmp_path):
    folder = tmp_path / "generator"
    replace_folder(folder, _write("one"))
    replace_folder(folder, _write("two"))
    assert (folder / "model.txt").read_text(encoding="utf-8") == "two"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["generator"]


def test_an_interrupted_write_leaves_the_old_folder(tmp_path):
    folder = tmp_path / "generator"
    replace_folder(folder, _write("old"))
    half = Path(f"{folder}.new")
    half.mkdir()
    (half / "model.txt").write_text("half", encoding="utf-8")   # no COMPLETE
    settle_folder(folder)
    assert (folder / "model.txt").read_text(encoding="utf-8") == "old"
    assert not half.exists()


def test_an_interrupted_swap_finishes(tmp_path):
    folder = tmp_path / "generator"
    replace_folder(folder, _write("old"))
    done = Path(f"{folder}.new")
    done.mkdir()
    (done / "model.txt").write_text("new", encoding="utf-8")
    (done / "COMPLETE").write_text("ok", encoding="utf-8")
    folder.rename(Path(f"{folder}.old"))                        # crash here
    settle_folder(folder)
    assert (folder / "model.txt").read_text(encoding="utf-8") == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["generator"]


# ====================================================== warehouse inputs ====

def test_warehouse_inputs_look_like_what_the_api_sends():
    columns = _warehouse()
    for seed in range(50):
        gold = random.Random(seed).sample(sorted(TABLES), random.Random(seed).randint(1, 3))
        context = warehouse_schema_context(columns, gold, random.Random(seed))
        sent = [part.split(" : ")[0] for part in context.compact.split(" | ")]
        assert set(gold) <= set(sent)
        assert WAREHOUSE_TABLES[0] <= len(sent) <= WAREHOUSE_TABLES[1]
        assert len(sent) >= len(gold)
    compact = warehouse_schema_context(columns, ["shipments"], random.Random(1)).compact
    shipments = next(p for p in compact.split(" | ") if p.startswith("shipments : "))
    assert "units?" in shipments and "carrier?" not in shipments


def test_a_schema_that_does_not_fit_loses_distractors_not_gold():
    columns = _warehouse()
    context = warehouse_schema_context(
        columns, ["orders"], random.Random(3), fits=lambda text: text.count("|") < 1)
    assert context.compact.startswith("orders : ")
    assert " | " not in context.compact


def test_a_spider_row_keeps_its_own_schema_in_the_mix():
    spider = {"question": "How many singers?", "sql": "SELECT COUNT(*) FROM singer",
              "tables": ["singer"],
              "schema": {"tables": {"singer": ["singer_id", "name"]}, "foreign_keys": []}}
    warehouse = {"question": "How many orders?", "sql": "SELECT COUNT(*) FROM orders",
                 "tables": ["orders"], "template": "x"}
    (spider_input, _), (warehouse_input, _) = build_examples(
        [spider, warehouse], random.Random(0), warehouse=_warehouse())
    assert "singer : singer_id? , name?" in spider_input
    assert "orders : " in warehouse_input and "singer" not in warehouse_input


def test_a_resume_belongs_to_one_run(tmp_path):
    data = tmp_path / "train.jsonl"
    data.write_text('{"q": 1}\n', encoding="utf-8")
    args = Namespace(stage=2, epochs=6, batch=8, accumulate=2, lr=5e-5, limit=0,
                     balance=0, with_spider=True)
    first = fingerprint(args, [data], _warehouse())
    assert fingerprint(args, [data], _warehouse()) == first
    assert fingerprint(Namespace(**{**vars(args), "epochs": 5}), [data],
                       _warehouse()) != first
    data.write_text('{"q": 2}\n', encoding="utf-8")
    assert fingerprint(args, [data], _warehouse()) != first


# ======================================================= retriever batches ====

def test_no_batch_holds_the_same_table_twice():
    examples = [(f"q{i}", f"doc{i % 5}", f"doc{(i + 1) % 5}") for i in range(40)]
    batches, rest = batches_without_duplicates(examples, 8, random.Random(0))
    for batch in batches:
        positives = [b[1] for b in batch]
        assert len(set(positives)) == len(positives)
        assert not set(positives) & {b[2] for b in batch}
        assert len(batch) >= 2
    assert sum(len(b) for b in batches) + len(rest) == len(examples)
