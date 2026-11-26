"""The recall table for Model A (§12.2).

Three retrievers, the same questions, the same metric:

    lexical              token overlap. No model. The off-the-shelf baseline
                         the comparative study needs a row for.
    MiniLM off-the-shelf all-MiniLM-L6-v2 as published
    MiniLM fine-tuned    the same model after ml/retriever_train.py

Two metrics, both reported, never mixed up:

    recall@k          §12.2's definition: the share of the tables the gold
                      queries need that are in the top k, over all of them.
    strict_recall@k   every gold table of a question inside the top k. The
                      generator is handed the top k and nothing else, so a
                      query needing three tables of which two were retrieved
                      cannot be written; this is the stricter, honest view.

Two sets, because they answer different questions:

    Spider dev    20 databases never seen in training -- does it generalise
                  to a schema it has never read?
    warehouse     the synthetic held-out test split -- does it work on the 18
                  tables the demo actually asks about? Each warehouse table is
                  described exactly as the API describes it at serving time
                  (ml/warehouse.py), every column with its description.

These are measured on synthetic held-out shapes; the hand-written test set of
§14.1 is step 8's.

    python -m ml.retriever_eval
"""

from __future__ import annotations

import json
import time

from ml.paths import RESULTS, RETRIEVER, SPIDER, SYNTH, read_jsonl
from core.schema_retriever import table_document
from ml.warehouse import registry_columns, table_documents

KS = (1, 3, 5, 10)


def _spider_cases(limit: int | None = None) -> list[dict]:
    cases = []
    for row in read_jsonl(SPIDER / "dev.jsonl"):
        cases.append({
            "question": row["question"],
            "gold": [t for t in row["tables"] if t in row["schema"]["tables"]],
            "tables": row["schema"]["tables"],
            "foreign_keys": row["schema"]["foreign_keys"],
        })
        if limit and len(cases) >= limit:
            break
    return [c for c in cases if c["gold"]]


def _warehouse_cases() -> list[dict]:
    """The held-out test split, over the registry's own columns and text."""
    columns = registry_columns()
    documents = table_documents(columns)
    tables: dict[str, list[str]] = {}
    for column in columns:
        tables.setdefault(column.table_name, []).append(column.column_name)
    return [
        {"question": row["question"],
         "gold": [t for t in row["tables"] if t in tables],
         "tables": tables, "columns": columns, "documents": documents}
        for row in read_jsonl(SYNTH / "test.jsonl")
        if [t for t in row["tables"] if t in tables]
    ]


def _columns(case: dict):
    """The case's schema as the registry holds it, foreign keys and all: the
    registry's own rows for the warehouse, Spider's tables.json otherwise."""
    if "columns" in case:
        return case["columns"]
    from ml.serialize import columns_for  # noqa: PLC0415

    return columns_for(case["tables"], case.get("foreign_keys", []))


# ------------------------------------------------------------- retrievers ---

def _lexical_ranking(case: dict) -> list[str]:
    from core.schema_retriever import LexicalRetriever  # noqa: PLC0415

    scored = LexicalRetriever().search(case["question"], _columns(case),
                                       k=len(case["tables"]))
    return [s.table.split(".")[-1] for s in scored]


def _embedding_ranking(model, cases: list[dict]) -> list[list[str]]:
    from sentence_transformers import util  # noqa: PLC0415

    questions = model.encode([c["question"] for c in cases],
                             convert_to_tensor=True, normalize_embeddings=True,
                             batch_size=64, show_progress_bar=False)

    rankings: list[list[str]] = []
    cache: dict[tuple[str, ...], tuple[list[str], object]] = {}
    for index, case in enumerate(cases):
        key = tuple(sorted(case["tables"]))
        if key not in cache:
            names = sorted(case["tables"])
            documents = [case["documents"][n] if "documents" in case
                         else table_document(n, case["tables"][n]) for n in names]
            cache[key] = (names, model.encode(documents, convert_to_tensor=True,
                                              normalize_embeddings=True,
                                              show_progress_bar=False))
        names, matrix = cache[key]
        scores = util.cos_sim(questions[index], matrix)[0]
        order = scores.argsort(descending=True).tolist()
        rankings.append([names[i] for i in order])
    return rankings


def _completed(ranking: list[str], case: dict, k: int) -> set[str]:
    """The tables the pipeline would actually send: the top k, plus whatever a
    join between them has to pass through."""
    from core.schema_retriever import Scored, complete_join_paths  # noqa: PLC0415

    columns = _columns(case)
    by_table: dict[str, list] = {}
    for column in columns:
        by_table.setdefault(column.table_name, []).append(column)

    scored = [Scored(f"public.{name}", 0.9, by_table[name])
              for name in ranking[:k] if name in by_table]
    completed = complete_join_paths(scored, columns)
    return {s.table.split(".")[-1] for s in completed if s.above_cutoff}


def recall_at_k(rankings: list[list[str]], cases: list[dict], *,
                join_paths: bool = False) -> dict[str, float]:
    """recall@k (§12.2: share of all needed tables found in the top k) and
    strict_recall@k (share of questions with every needed table found)."""
    out: dict[str, float] = {"n": len(cases)}
    for k in KS:
        complete = found = needed = 0
        for ranking, case in zip(rankings, cases):
            sent = (_completed(ranking, case, k) if join_paths
                    else set(ranking[:k]))
            gold = set(case["gold"])
            complete += gold <= sent
            found += len(gold & sent)
            needed += len(gold)
        out[f"recall@{k}"] = round(found / max(1, needed), 4)
        out[f"strict_recall@{k}"] = round(complete / max(1, len(cases)), 4)
    return out


def evaluate(name: str, cases: list[dict]) -> dict[str, dict]:
    from sentence_transformers import SentenceTransformer  # noqa: PLC0415

    results: dict[str, dict] = {}
    rankings_by_model: dict[str, list[list[str]]] = {}

    started = time.monotonic()
    rankings_by_model["lexical"] = [_lexical_ranking(c) for c in cases]
    results["lexical"] = recall_at_k(rankings_by_model["lexical"], cases)
    results["lexical"]["seconds"] = round(time.monotonic() - started, 1)

    for label, path in (("minilm-off-the-shelf", "sentence-transformers/all-MiniLM-L6-v2"),
                        ("minilm-fine-tuned", str(RETRIEVER))):
        if label == "minilm-fine-tuned" and not (RETRIEVER / "config.json").exists():
            print(f"  {label}: not trained yet, skipped")
            continue
        started = time.monotonic()
        model = SentenceTransformer(path)
        rankings_by_model[label] = _embedding_ranking(model, cases)
        results[label] = recall_at_k(rankings_by_model[label], cases)
        results[label]["seconds"] = round(time.monotonic() - started, 1)

    # And what the pipeline actually sends: retrieval PLUS join-path
    # completion. Retrieval scores each table against the question on its own,
    # so it cannot score a table the question never mentions -- and a join has
    # to pass through exactly those. Measuring retrieval alone measures a
    # component; this measures the step.
    for label in list(results):
        results[f"{label} + join paths"] = recall_at_k(
            rankings_by_model[label], cases, join_paths=True)

    print(f"\n{name}: {len(cases)} questions")
    header = "  {:<34}" + "".join(f"  {'recall@' + str(k):>10}" for k in KS)
    print(header.format("retriever"))
    for label, scores in results.items():
        row = f"  {label:<34}" + "".join(
            f"  {scores[f'recall@{k}'] * 100:9.1f}%" for k in KS)
        print(row)
    return results


def main() -> None:
    everything = {
        "definitions": {
            "recall@k": "§12.2: share of all the tables the gold queries need "
                        "that are in the top k",
            "strict_recall@k": "share of questions with every needed table in the top k",
            "measured_on": "Spider dev; the synthetic held-out test split "
                           "(ml/data/synth/test.jsonl)",
        },
        "spider-dev": evaluate("Spider dev (unseen databases)", _spider_cases()),
        "warehouse-test": evaluate("Warehouse test pairs", _warehouse_cases()),
    }
    (RESULTS / "retriever-recall.json").write_text(
        json.dumps(everything, indent=2), encoding="utf-8")
    print(f"\nwritten to {RESULTS / 'retriever-recall.json'}")


if __name__ == "__main__":
    main()
