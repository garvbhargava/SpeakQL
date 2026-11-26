"""Measures §5.5's two figures through the real API, the way a client sees them.

For each question it notes two moments after the request leaves:

    rows ready     the stage event for step 10 ("Drawing the chart"), which the
                   API sends only once the query has run and its rows are back
    full answer    the answer event itself, which carries the explanation

and the route the answer's seal reports (local: CodeT5 wrote it; fallback:
Gemma did). The questions are a fixed, seeded sample of the synthetic test
split, so the run can be repeated. The first question only warms the models
up and is not counted.

    SPEAKQL_TOKEN=... python scripts/timing.py --questions ml/data/synth/test.jsonl

The token is a session's access token (§10.1); this script never prints it.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from demo import Api  # noqa: E402  - the same HTTP client the demo uses


def time_one(api: Api, question: str, connection_id: int) -> dict:
    """Ask one question and note when the rows and the full answer arrived."""
    started = time.monotonic()
    rows_at = None
    record = {"question": question, "outcome": None}
    body = {"question": question, "connection_id": connection_id, "persona": "workbench"}
    for event, data in api.stream("/api/ask", body):
        now = time.monotonic() - started
        if event == "stage" and data["step"] == 10:
            rows_at = now
        elif event == "answer":
            record["outcome"] = "answer"
            record["rows_s"] = round(rows_at, 2) if rows_at is not None else None
            record["answer_s"] = round(now, 2)
            record["route"] = data["seal"]["route"]
            record["escalated"] = data["seal"]["escalated"]
        elif event not in ("stage", "done"):
            record["outcome"] = event
    return record


def summary(records: list[dict], route: str) -> dict:
    """Median and range of both figures for one route."""
    these = [r for r in records if r.get("route") == route]
    if not these:
        return {"route": route, "n": 0}
    rows = [r["rows_s"] for r in these if r["rows_s"] is not None]
    full = [r["answer_s"] for r in these]
    return {"route": route, "n": len(these),
            "rows_median_s": round(statistics.median(rows), 2),
            "rows_range_s": [min(rows), max(rows)],
            "answer_median_s": round(statistics.median(full), 2),
            "answer_range_s": [min(full), max(full)]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", required=True, help="a JSONL file with a 'question' field")
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--out", default="ml/results/timing.jsonl")
    args = parser.parse_args()

    api = Api(args.base)
    api.token = os.environ.get("SPEAKQL_TOKEN")
    if not api.token:
        raise SystemExit("set SPEAKQL_TOKEN to a session's access token")
    status, connections = api.call("/api/connections")
    if status != 200 or not connections:
        raise SystemExit(f"no databases for this session ({status})")
    connection_id = connections[0]["id"]

    with open(args.questions, encoding="utf-8") as f:
        pool = [json.loads(line)["question"] for line in f if line.strip()]
    questions = random.Random(args.seed).sample(pool, min(args.count, len(pool)))

    print("warming up (not counted)", flush=True)
    time_one(api, questions[0], connection_id)

    records = []
    with open(args.out, "w", encoding="utf-8") as out:
        for n, question in enumerate(questions, start=1):
            record = time_one(api, question, connection_id)
            records.append(record)
            out.write(json.dumps(record) + "\n")
            print(f"{n}/{len(questions)} {record.get('route')} rows={record.get('rows_s')}s "
                  f"answer={record.get('answer_s')}s outcome={record['outcome']}", flush=True)

    for route in ("local", "fallback"):
        print(json.dumps(summary(records, route)))
    others = [r["outcome"] for r in records if r["outcome"] != "answer"]
    print(json.dumps({"not_answered": len(others), "outcomes": sorted(set(others))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
