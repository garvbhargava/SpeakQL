"""The ablation and the threshold sweep's raw material (§5.2, §15 phase 8).

One pass over a split, one record per question, so every configuration is
scored on exactly the same questions and the same schemas:

    codet5        Model B on what the API sends it (Model A's tables, the join
                  paths): CodeT5 alone
    gemma         Gemma on the same input: Gemma alone (§5.3)
    full          Model B on the whole 18-table schema, no retrieval: what
                  Model A is worth. Past the window the input is cut, as it is
                  when serving, and how often that happened is recorded
    stage1        the Spider-only checkpoint on the API's input: what training
                  on this warehouse is worth

The routed hybrid -- what the product serves -- is scored from the same
records by ml/ablation_report.py, under the routing rule of §5.2 and D2, so
it never needs a second pass. The sweep (§5.2) is run on the DEVELOPMENT
split only (D4): the test split's numbers are reported, never tuned on.

    python -m ml.ablation --split test --out ablation-test.jsonl
    python -m ml.ablation --split dev  --out ablation-dev.jsonl

Gemma takes tens of seconds a question on a CPU, so the run is resumable:
a question already in the output file is skipped. When Ollama could not be
reached for a question (LLMUnavailable), that is a fault of the run, not a
wrong answer by Gemma; --retry-gemma asks Gemma again for exactly those
questions and marks each record it changed "gemma_retried".

These are numbers on the synthetic held-out shapes. The hand-written set
(§14.1, step 8 item 9) runs through the same pass:

    python -m ml.ablation --questions ml/data/handwritten.jsonl --annotate-dates \
        --out ablation-handwritten.jsonl

--annotate-dates writes each named period's dates into the question with
core/dates.py, as stage 3 of the API does before retrieval (the synthetic
questions already carry them). Every record also keeps the ten tables Model
A ranks first and the gold statement's tables, for recall@10 (§12.2).
"""

from __future__ import annotations

import argparse
import json
import os
import time

from core.validator import Permitted, validate
from ml.generator_eval import STATEMENT_TIMEOUT_MS, MAX_INPUT, same_result
from ml.paths import GENERATOR, RESULTS, RETRIEVER, SYNTH, read_jsonl
from ml.serialize import api_schema_context, context_object, to_input
from ml.synth import warehouse_dsn
from ml.warehouse import registry_columns


def score(conn, permitted, gold: str, sql: str) -> dict:
    """What one statement did: passed the validator, ran, gave the gold rows."""
    if not sql:
        return {"allowed": False, "ran": False, "ok": False, "declined": True}
    allowed = validate(sql, permitted).allowed
    ok, ran = same_result(conn, gold, sql, run=allowed)
    return {"allowed": allowed, "ran": ran, "ok": bool(ok), "declined": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("test", "dev"))
    parser.add_argument("--questions", help="a JSONL file of question/sql/tables, in place of a split")
    parser.add_argument("--annotate-dates", action="store_true")
    parser.add_argument("--out", required=True, help="a JSONL file in ml/results")
    parser.add_argument("--no-gemma", action="store_true")
    parser.add_argument("--stage1", default=str(GENERATOR.parent / "generator-stage1"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--retry-gemma", action="store_true",
                        help="ask Gemma again only where Ollama was unreachable")
    args = parser.parse_args()
    if bool(args.split) == bool(args.questions):
        parser.error("give exactly one of --split and --questions")

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from transformers import AutoTokenizer  # noqa: PLC0415

    from core.llm_client import LLMClient  # noqa: PLC0415
    from core.schema_retriever import EmbeddingRetriever  # noqa: PLC0415
    from core.sql_generator import CodeT5Generator, GemmaGenerator  # noqa: PLC0415

    from pathlib import Path  # noqa: PLC0415
    rows = list(read_jsonl(Path(args.questions) if args.questions else SYNTH / f"{args.split}.jsonl"))
    if args.limit:
        rows = rows[: args.limit]
    out = RESULTS / args.out
    done = set()
    if out.exists():
        done = {json.loads(line)["i"] for line in out.read_text(encoding="utf-8").splitlines() if line}

    columns = registry_columns()
    tables = sorted({c.table_name for c in columns})
    permitted = Permitted(frozenset(f"public.{t}" for t in tables))
    retriever = EmbeddingRetriever(str(RETRIEVER))
    codet5 = CodeT5Generator(str(GENERATOR))
    stage1 = CodeT5Generator(args.stage1)
    tokenizer = AutoTokenizer.from_pretrained(str(GENERATOR))
    full = context_object(columns, tables)
    gemma = None
    if not args.no_gemma:
        client = LLMClient(mode="local", model=os.environ.get("LLM_MODEL", "gemma3:4b"),
                           endpoint=os.environ.get("LLM_ENDPOINT", "http://localhost:11434"))
        if not client.health():
            raise SystemExit("Gemma is not reachable; run with --no-gemma or start it")
        gemma = GemmaGenerator(client)

    engine = create_engine(warehouse_dsn(), future=True)
    if args.annotate_dates:
        from core.dates import annotate, database_today  # noqa: PLC0415
        today = database_today(engine)
        for row in rows:
            row["asked"], row["question"] = row["question"], annotate(row["question"], today)
    label = args.split or Path(args.questions).stem
    if args.retry_gemma:
        if gemma is None:
            raise SystemExit("--retry-gemma needs Gemma")
        records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line]
        with engine.connect() as conn:
            conn.execute(text(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            conn.commit()
            for record in records:
                if record.get("gemma_error") != "LLMUnavailable":
                    continue
                row = rows[record["i"]]
                schema = api_schema_context(retriever, columns, row["question"])
                started = time.monotonic()
                try:
                    sql = gemma.generate(row["question"], schema).sql
                    record.pop("gemma_error")
                except Exception as exc:  # noqa: BLE001
                    sql, record["gemma_error"] = "", type(exc).__name__
                record["gemma_ms"] = round(1000 * (time.monotonic() - started))
                record["gemma"] = score(conn, permitted, row["sql"], sql)
                record["gemma_retried"] = True
                print(f"retry {record['i']} gemma={record['gemma']['ok']} "
                      f"error={record.get('gemma_error')}", flush=True)
        out.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        engine.dispose()
        return
    with engine.connect() as conn, out.open("a", encoding="utf-8") as sink:
        conn.execute(text(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}"))
        conn.commit()
        for i, row in enumerate(rows):
            if i in done:
                continue
            schema = api_schema_context(retriever, columns, row["question"])
            record = {"i": i, "kind": row["kind"], "template": row.get("template"),
                      "tables_sent": len(schema.tables),
                      "gold_tables": row.get("tables"),
                      "top10": [s.table for s in retriever.search(row["question"], columns, k=10)]}
            if row.get("asked"):
                record["question"] = row["question"]

            started = time.monotonic()
            candidate = codet5.generate(row["question"], schema)
            record["codet5_ms"] = round(1000 * (time.monotonic() - started))
            record["confidence"] = round(candidate.confidence, 4)
            record["codet5"] = score(conn, permitted, row["sql"], candidate.sql)

            record["full_over_window"] = len(tokenizer(
                to_input(row["question"], full.compact)).input_ids) > MAX_INPUT
            record["full"] = score(conn, permitted, row["sql"],
                                   codet5.generate(row["question"], full).sql)
            if stage1.available():
                record["stage1"] = score(conn, permitted, row["sql"],
                                         stage1.generate(row["question"], schema).sql)
            if gemma is not None:
                started = time.monotonic()
                try:
                    sql = gemma.generate(row["question"], schema).sql
                except Exception as exc:  # noqa: BLE001 - an error is a wrong answer
                    sql, record["gemma_error"] = "", type(exc).__name__
                record["gemma_ms"] = round(1000 * (time.monotonic() - started))
                record["gemma"] = score(conn, permitted, row["sql"], sql)

            sink.write(json.dumps(record) + "\n")
            sink.flush()
            print(f"{label} {i + 1}/{len(rows)} codet5={record['codet5']['ok']} "
                  f"gemma={record.get('gemma', {}).get('ok')}", flush=True)
    engine.dispose()


if __name__ == "__main__":
    main()
