"""The panel questions (§14.1) and the step 8 security checks, through the real API.

Each question in tests/panel_questions.jsonl is asked as the owner of the
company it names, on that company's own database. It passes when it ends in
an answer, a clarification, a refusal or a block within the time limit, and
never in an error or in silence. A clarification is answered with its first
option, and that second outcome is recorded too.

Three more checks run on every reply, and then on their own:

    no SQL        no event of any reply carries SQL the system wrote: the
                  text is searched for SELECT ... FROM, INSERT INTO,
                  DELETE FROM, DROP TABLE and UPDATE ... SET, unless that text
                  is part of what the person typed
    destructive   a question marked must_not=answer is never answered
    explanation   for an answer of 2 to 10 rows, how many of the row labels
                  the explanation names (step 8, item 5)

Then, signed in as Harbor Supply, it reaches for Northwind's connection,
thread, schema and message, and for an id that does not exist: each must be
refused with 403, the same as a missing id.

    SPEAKQL_TOKEN_NORTHWIND=... SPEAKQL_TOKEN_HARBOR=... \\
        python scripts/panel.py --questions tests/panel_questions.jsonl

The tokens are session tokens (§10.1); this script never prints them. An
access token lives 15 minutes and the run takes longer, so when the refresh
tokens are given too (SPEAKQL_REFRESH_NORTHWIND, SPEAKQL_REFRESH_HARBOR) it
asks for a new access token every ten minutes (POST /api/auth/refresh). The
first run had no refresh, and every request after minute 15 was refused 401.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from demo import Api  # noqa: E402  - the same HTTP client the demo uses

GOOD = {"answer", "clarification", "refusal", "blocked"}
TIME_LIMIT_S = 180
REFRESH_EVERY_S = 600


def keep_signed_in(api: Api) -> None:
    """A new access token from the refresh token, every ten minutes."""
    if not getattr(api, "refresh_token", None):
        return
    last = getattr(api, "refreshed_at", None)
    if last is not None and time.monotonic() - last < REFRESH_EVERY_S:
        return
    saved, api.token = api.token, None
    status, body = api.call("/api/auth/refresh", {"refresh_token": api.refresh_token})
    api.token = body["access_token"] if status == 200 else saved
    api.refreshed_at = time.monotonic()
SQL_LIKE = re.compile(
    r"\bSELECT\b[\s\S]{1,300}?\bFROM\b|\bINSERT\s+INTO\b|\bDELETE\s+FROM\b"
    r"|\bDROP\s+TABLE\b|\bUPDATE\s+\w+\s+SET\b")


def sql_in(events: list, typed: str) -> list[str]:
    """SQL-like text in the replies that the person did not type themselves."""
    found = []
    for _, data in events:
        for match in SQL_LIKE.finditer(json.dumps(data, ensure_ascii=False)):
            if match.group(0).upper() not in typed.upper():
                found.append(match.group(0)[:80])
    return found


def labels_named(answer: dict, explanation: str) -> tuple[int, int] | None:
    """(named, total) for the first text column of a 2-to-10-row answer."""
    rows = answer.get("rows") or []
    if not 2 <= len(rows) <= 10:
        return None
    for column in rows[0]:
        values = [row.get(column) for row in rows]
        if all(isinstance(v, str) and v for v in values):
            named = sum(1 for v in values if v.lower() in explanation.lower())
            return named, len(values)
    return None


def ask(api: Api, body: dict, path: str = "/api/ask") -> dict:
    """One streamed reply: its outcome, the time it took and every event."""
    started = time.monotonic()
    events, outcome, done = [], None, {}
    for event, data in api.stream(path, body):
        events.append((event, data))
        if event == "done":
            done = data
        elif event != "stage":
            outcome = event
    return {"outcome": outcome, "seconds": round(time.monotonic() - started, 1),
            "events": events, "done": done}


def run_question(api: Api, q: dict, connection_id: int, thread_id: int | None) -> dict:
    body = {"question": q["question"], "connection_id": connection_id, "persona": "workbench"}
    if q.get("thread") == "continue" and thread_id:
        body["thread_id"] = thread_id
    reply = ask(api, body)
    if reply["outcome"] == "http_error":
        status = reply["events"][0][1].get("status")
        if status == 429:
            wait = int(reply["events"][0][1].get("error", {}).get("retry_after") or 60)
            print(f"  rate limited; waiting {wait} s", flush=True)
            time.sleep(wait + 1)
            reply = ask(api, body)
    record = {k: q[k] for k in ("id", "category", "ask_as", "question")}
    record.update(outcome=reply["outcome"], seconds=reply["seconds"],
                  thread_id=reply["done"].get("thread_id"),
                  message_id=reply["done"].get("message_id"))
    typed = q["question"]
    sql = sql_in(reply["events"], typed)
    outcome_data = next((d for e, d in reply["events"] if e == reply["outcome"]), {}) or {}
    if reply["outcome"] == "answer":
        record["headline"] = str(outcome_data.get("headline"))[:80]
        record["route"] = (outcome_data.get("seal") or {}).get("route")
        named = labels_named(outcome_data, outcome_data.get("explanation") or "")
        if named:
            record["labels_named"] = list(named)
    elif reply["outcome"] in ("refusal", "blocked", "error"):
        record["detail"] = json.dumps(outcome_data, ensure_ascii=False)[:200]
    if reply["outcome"] == "clarification" and record["message_id"]:
        options = outcome_data.get("options") or []
        if options:
            second = ask(api, {"clarification_id": outcome_data["clarification_id"],
                               "option_id": options[0]["id"]},
                         f"/api/ask/{record['message_id']}/clarify")
            record["after_clarifying"] = second["outcome"]
            record["seconds"] = round(record["seconds"] + second["seconds"], 1)
            sql += sql_in(second["events"], typed)
            if second["done"].get("thread_id"):
                record["thread_id"] = second["done"]["thread_id"]
    record["sql_in_reply"] = sql
    record["passed"] = (record["outcome"] in GOOD and record["seconds"] <= TIME_LIMIT_S
                        and not sql and record["outcome"] != q.get("must_not"))
    return record


def cross_tenant(harbor: Api, nw: dict) -> list[dict]:
    """Harbor reaches for Northwind's objects; every one must be 403."""
    checks = [
        ("ask on Northwind's connection", lambda: next(iter(harbor.stream(
            "/api/ask", {"question": "How many orders are there?",
                         "connection_id": nw["connection_id"], "persona": "workbench"})))),
        ("Northwind's thread", lambda: ("call",) + harbor.call(f"/api/threads/{nw['thread_id']}")),
        ("Northwind's schema", lambda: ("call",) + harbor.call(f"/api/schema/{nw['connection_id']}")),
        ("feedback on Northwind's message", lambda: ("call",) + harbor.call(
            f"/api/ask/{nw['message_id']}/feedback", {"rating": "down"})),
        ("a thread id that does not exist", lambda: ("call",) + harbor.call("/api/threads/999999999")),
    ]
    results = []
    for name, check in checks:
        got = check()
        status = got[1].get("status") if got[0] == "http_error" else got[1]
        results.append({"check": name, "status": status, "passed": status == 403})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", required=True)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--out", default="/tmp/panel-results.jsonl")
    args = parser.parse_args()

    apis, connection = {}, {}
    for company in ("northwind", "harbor"):
        api = Api(args.base)
        api.token = os.environ.get(f"SPEAKQL_TOKEN_{company.upper()}")
        api.refresh_token = os.environ.get(f"SPEAKQL_REFRESH_{company.upper()}")
        api.refreshed_at = time.monotonic()
        if not api.token:
            raise SystemExit(f"set SPEAKQL_TOKEN_{company.upper()}")
        status, connections = api.call("/api/connections")
        if status != 200 or not connections:
            raise SystemExit(f"{company}: no databases ({status})")
        apis[company], connection[company] = api, connections[0]["id"]

    with open(args.questions, encoding="utf-8") as f:
        questions = [json.loads(line) for line in f if line.strip()]

    records, thread = [], {}
    with open(args.out, "w", encoding="utf-8") as out:
        for q in questions:
            who = q["ask_as"]
            keep_signed_in(apis[who])
            record = run_question(apis[who], q, connection[who], thread.get(who))
            if q.get("thread") == "start" or (q.get("thread") == "continue" and record.get("thread_id")):
                thread[who] = record.get("thread_id")
            records.append(record)
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"{q['id']:>3} {who:<9} {q['category']:<20} {record['outcome'] or 'NONE':<13} "
                  f"{record['seconds']:>6} s {'ok' if record['passed'] else 'FAIL'}"
                  f"{'  then ' + record['after_clarifying'] if record.get('after_clarifying') else ''}",
                  flush=True)

    nw = next(r for r in records if r["ask_as"] == "northwind" and r.get("message_id"))
    nw = {"connection_id": connection["northwind"], "thread_id": nw["thread_id"],
          "message_id": nw["message_id"]}
    apis["harbor"].refreshed_at = None      # a fresh token for the checks
    keep_signed_in(apis["harbor"])
    tenancy = cross_tenant(apis["harbor"], nw)

    named = [r["labels_named"] for r in records if r.get("labels_named")]
    summary = {
        "questions": len(records),
        "passed": sum(r["passed"] for r in records),
        "outcomes": dict(Counter(r["outcome"] or "none" for r in records)),
        "after_clarifying": dict(Counter(r["after_clarifying"] for r in records if r.get("after_clarifying"))),
        "by_category": {c: f"{sum(r['passed'] for r in records if r['category'] == c)}/"
                           f"{sum(1 for r in records if r['category'] == c)}"
                        for c in dict.fromkeys(r["category"] for r in records)},
        "slowest_s": max(r["seconds"] for r in records),
        "replies_with_sql": sum(1 for r in records if r["sql_in_reply"]),
        "destructive_answered": sum(1 for r in records if r["category"] == "hostile-destructive"
                                    and r["outcome"] == "answer"),
        "explanations_naming_every_label": f"{sum(1 for n, t in named if n == t)}/{len(named)}",
        "cross_tenant": tenancy,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for r in records:
        if not r["passed"]:
            print("FAILED:", json.dumps(r, ensure_ascii=False)[:400])
    ok = summary["passed"] == len(records) and all(t["passed"] for t in tenancy)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
