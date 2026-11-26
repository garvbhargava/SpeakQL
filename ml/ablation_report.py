"""Scores ml/ablation.py's records: the five configurations, and the sweep.

    python -m ml.ablation_report ml/results/ablation-test.jsonl
    python -m ml.ablation_report ml/results/ablation-dev.jsonl --sweep

The routed hybrid is the product's rule (§5.2, D2): CodeT5's statement is
served when it passes the validator and its confidence is at least
CONFIDENCE_HIGH; if the database then refuses it, Gemma writes it once (D2).
Anything else goes to Gemma. A batch run has nobody to answer a
clarification, so the uncertain band goes to Gemma here, and that is said.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def routed(record: dict, high: float) -> tuple[bool, bool]:
    """(right?, served locally?)"""
    c = record["codet5"]
    if c["allowed"] and record["confidence"] >= high:
        if c["ran"]:
            return c["ok"], True
        return record.get("gemma", {}).get("ok", False), False   # D2
    return record.get("gemma", {}).get("ok", False), False


def report(records: list[dict], high: float) -> dict:
    n = len(records)
    pct = lambda k: round(100 * k / max(1, n), 1)  # noqa: E731
    out = {"n": n}
    for name in ("codet5", "gemma", "full", "stage1"):
        have = [r for r in records if name in r]
        if have:
            ok = sum(r[name]["ok"] for r in have)
            out[name] = {"n": len(have), "correct": ok, "execution_pct": round(100 * ok / len(have), 1),
                         "valid_pct": round(100 * sum(r[name]["ran"] for r in have) / len(have), 1)}
    if all("gemma" in r for r in records):
        right = local = 0
        for r in records:
            ok, here = routed(r, high)
            right += ok
            local += here
        out["routed"] = {"n": n, "correct": right, "execution_pct": pct(right),
                         "served_locally_pct": pct(local), "high": high}
    scored = [r for r in records if r.get("gold_tables") and "top10" in r]
    if scored:
        # §12.2: the share of all needed tables in the top 10, and strictly,
        # the share of questions with every needed table there.
        # Model A names tables with their schema (public.orders), the gold
        # statement without it; compare the bare names.
        top = [{t.split(".")[-1] for t in r["top10"]} for r in scored]
        needed = sum(len(r["gold_tables"]) for r in scored)
        found = sum(len(set(r["gold_tables"]) & t) for r, t in zip(scored, top))
        whole = sum(set(r["gold_tables"]) <= t for r, t in zip(scored, top))
        out["recall@10"] = round(100 * found / needed, 1)
        out["strict_recall@10"] = round(100 * whole / len(scored), 1)
    out["full_over_window"] = sum(r.get("full_over_window", False) for r in records)
    out["confidence_min"] = min(r["confidence"] for r in records)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("records")
    parser.add_argument("--high", type=float, default=0.63)
    parser.add_argument("--sweep", action="store_true")
    args = parser.parse_args()
    records = [json.loads(line) for line in Path(args.records).read_text(encoding="utf-8").splitlines() if line]
    print(json.dumps(report(records, args.high), indent=2))
    if args.sweep:
        print("threshold,served_locally_pct,execution_pct")
        for step in range(40, 101):
            t = step / 100
            right = local = 0
            for r in records:
                ok, here = routed(r, t)
                right += ok
                local += here
            print(f"{t:.2f},{100 * local / len(records):.1f},{100 * right / len(records):.1f}")


if __name__ == "__main__":
    main()
