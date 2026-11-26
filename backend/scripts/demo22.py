"""The 22-step demonstration (§14.2), through the real API, as one run.

Every step the interface performs is done here with the same calls, against
the running Full-Stack copy, and checked. Steps 10 (export) and 21 (voice)
are optional extras that were not built (§15, P2); they are reported as such.
Step 2 needs an external database on a public host; on one machine with no
such host the registration is refused at the first check, and that refusal,
with its reason, is what is checked.

The sign-in codes are printed in the API's log in development. This script
runs inside the api container and cannot read that log, so the job that
starts it copies every code it finds there into /tmp/codes.txt
("email code" per line), and the script waits for a new one.

Steps 16 to 20 correct three Northwind shipments. At the end the script
writes their units back to empty as the owner, so the warehouse is left as
the demo needs it: week 12 of 2025 with three cells to fill.

    python scripts/demo22.py --base http://web
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from demo import Api  # noqa: E402

CODES = "/tmp/codes.txt"
RESULTS: list[tuple[str, str, bool, str]] = []
SQL_LIKE = re.compile(r"\bSELECT\b[\s\S]{1,300}?\bFROM\b")


def record(step: str, what: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((step, what, ok, detail))
    print(f"{'ok  ' if ok else 'FAIL'} step {step:<3} {what}{'  -- ' + detail if detail else ''}", flush=True)
    return ok


# ------------------------------------------------------------------ sign-in --

def known_codes() -> set[str]:
    try:
        with open(CODES, encoding="utf-8") as f:
            return {line.strip() for line in f if line.strip()}
    except FileNotFoundError:
        return set()


def wait_for_code(email: str, before: set[str], timeout: float = 60) -> str:
    """The first code for `email` that was not in the log before the request."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for line in known_codes() - before:
            who, code = line.split()
            if who == email:
                return code
        time.sleep(1)
    raise SystemExit(f"no sign-in code for {email} arrived")


def sign_up(base: str, email: str, role_choice: str | None = None) -> tuple[Api, dict, dict]:
    api = Api(base)
    before = known_codes()
    status, started = api.call("/api/auth/signup", {"email": email})
    if status != 200:
        raise SystemExit(f"signup refused for {email}: {status} {started}")
    body = {"email": email, "code": wait_for_code(email, before)}
    if started.get("first_user"):
        body["role_choice"] = role_choice or "setting_up"
    status, session = api.call("/api/auth/verify", body)
    if status != 200:
        raise SystemExit(f"verify refused for {email}: {status} {session}")
    api.token = session["access_token"]
    return api, started, session


def sign_in(base: str, email: str) -> Api:
    api = Api(base)
    before = known_codes()
    status, _ = api.call("/api/auth/login/request-otp", {"email": email})
    if status == 429:
        time.sleep(65)
        api.call("/api/auth/login/request-otp", {"email": email})
    status, session = api.call("/api/auth/login/verify",
                               {"email": email, "code": wait_for_code(email, before)})
    if status != 200:
        raise SystemExit(f"sign-in refused for {email}: {status} {session}")
    api.token = session["access_token"]
    return api


# ------------------------------------------------------------------ asking ---

def ask(api: Api, connection: int, question: str, persona: str = "workbench",
        thread: int | None = None) -> dict:
    body = {"question": question, "connection_id": connection, "persona": persona}
    if thread:
        body["thread_id"] = thread
    return collect(api.stream("/api/ask", body))


def collect(events) -> dict:
    reply = {"outcome": None, "data": {}, "done": {}, "raw": []}
    for event, data in events:
        reply["raw"].append(data)
        if event == "done":
            reply["done"] = data
        elif event != "stage":
            reply["outcome"], reply["data"] = event, data
    reply["sql_seen"] = bool(SQL_LIKE.search(json.dumps(reply["raw"])))
    return reply


def headline(reply: dict) -> str:
    return str(reply["data"].get("headline", ""))


def upload(api: Api, csv_text: str, file_name: str, destination: dict, preview: bool = False):
    """multipart/form-data: the file and the destination as a JSON string."""
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="destination"\r\n\r\n'
        f'{json.dumps(destination)}\r\n',
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
        f'Content-Type: text/csv\r\n\r\n{csv_text}\r\n',
        f'--{boundary}--\r\n',
    ]
    request = urllib.request.Request(
        api.base + ("/api/datasets/preview" if preview else "/api/datasets"),
        data="".join(parts).encode(), method="POST",
        headers={"Authorization": f"Bearer {api.token}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(request, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


# ------------------------------------------------------------------ the demo --

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://web")
    args = parser.parse_args()
    base, stamp = args.base, time.strftime("%m%d%H%M%S")
    domain = f"demo{stamp}.co"

    # 1. An unseen domain, "I am setting this up": the person becomes owner.
    owner, started, session = sign_up(base, f"owner@{domain}", "setting_up")
    record("1", "sign up with an unseen domain and become owner",
           started.get("first_user") is True and session["person"].get("product_role", "owner") == "owner",
           f"organisation {session['organisation'].get('name')}")

    # 2. External database. No public host here: the host check refuses a
    #    private address and names the reason.
    status, result = owner.call("/api/connections", {
        "name": "Local test", "host": "db", "port": 5432, "database": "northwind_dw",
        "user": "speakql_ro", "password": "not-the-real-one"})
    checks = result.get("checks", []) if isinstance(result, dict) else []
    first = checks[0] if checks else {}
    record("2", "register an external database: the four checks run in order",
           bool(checks) and first.get("passed") is False and "private" in str(first.get("detail", "")),
           f"{status}; first check '{first.get('check')}' refused: {first.get('detail')}")

    # 3. A CSV into a new database.
    stores = ("store,city,monthly_sales\nNorth Point,Pune,120000\nRiverside,Nagpur,98000\n"
              "Lakeview,Indore,143500\nHill Road,Shimla,76000\nCentral Plaza,Bhopal,110250\n")
    new_db = f"demo_sales_{stamp}"
    status, pre = upload(owner, stores, "stores.csv",
                         {"mode": "new", "database_name": new_db, "table_name": "store_sales"}, preview=True)
    status, made = upload(owner, stores, "stores.csv",
                          {"mode": "new", "database_name": new_db, "table_name": "store_sales"})
    sales_db = made.get("dataset", {}).get("connection_id") if status == 201 else None
    record("3", "upload a CSV into a new database",
           status == 201 and made.get("rows_loaded") == 5 and made.get("reindexed") is True,
           f"preview named {pre.get('created_object')}; loaded {made.get('rows_loaded')} rows into {made.get('created_object')}")

    # 4. A second file as a table inside that database; the name is shown first.
    targets = "store,target\nNorth Point,125000\nRiverside,95000\nLakeview,150000\nHill Road,80000\nCentral Plaza,105000\n"
    dest = {"mode": "existing", "connection_id": sales_db, "table_name": "store_targets"}
    status_p, pre = upload(owner, targets, "targets.csv", dest, preview=True)
    status, made = upload(owner, targets, "targets.csv", dest)
    record("4", "upload a second file into the existing database, its name shown before creation",
           status == 201 and bool(pre.get("created_object")),
           f"shown {pre.get('created_object')}, created {made.get('created_object')}")

    # 5. Ask about the new table at once.
    reply = ask(owner, sales_db, "Which store had the highest monthly sales?")
    rows = reply["data"].get("rows") or []
    record("5", "ask about the uploaded table at once, no reindex step",
           reply["outcome"] == "answer" and "Lakeview" in json.dumps(rows), f"{headline(reply)}")

    # A second new database, for the viewer grant of step 6.
    status, made2 = upload(owner, "region,visits\nNorth,40\nSouth,55\n", "visits.csv",
                           {"mode": "new", "database_name": f"demo_visits_{stamp}", "table_name": "visits"})
    visits_db = made2.get("dataset", {}).get("connection_id")

    # 6 and 7. A second person from the same domain joins with no question asked
    #    and waits for approval; an employee is invited; the owner approves and
    #    grants one database as analyst and one as viewer.
    member, started_m, _ = sign_up(base, f"member@{domain}")
    joined_quietly = started_m.get("first_user") is False
    status, invite = owner.call("/api/org/invitations", {"email": f"invitee@{domain}", "grants": []})
    _, people = owner.call("/api/org/people")
    pending = [p for p in people if p["person"]["email"] == f"member@{domain}"]
    person_id = pending[0]["person"]["id"] if pending else None
    status_a, _ = owner.call(f"/api/org/people/{person_id}/approve", {})
    status_g1, _ = owner.call("/api/org/grants", {"person_id": person_id, "connection_id": sales_db, "db_role": "analyst"})
    status_g2, _ = owner.call("/api/org/grants", {"person_id": person_id, "connection_id": visits_db, "db_role": "viewer"})
    record("6", "invite an employee; approve the pending signup; grant analyst and viewer",
           status == 201 and status_a == 200 and status_g1 in (200, 201) and status_g2 in (200, 201),
           f"invite {status}, approve {status_a}, grants {status_g1}/{status_g2}")
    record("7", "a second person from the same domain is asked nothing and becomes a member",
           joined_quietly and bool(pending) and pending[0]["product_role"] == "member",
           f"state before approval: {pending[0]['state'] if pending else 'not found'}")

    # Northwind, for steps 8 to 20: its owner, and a member who signs up the
    # same way, is approved and granted the warehouse as analyst.
    garv = sign_in(base, "garv@northwind.co")
    _, nw_connections = garv.call("/api/connections")
    nw = nw_connections[0]["id"]
    priya, _, _ = sign_up(base, f"priya{stamp}@northwind.co")
    _, people = garv.call("/api/org/people")
    priya_id = next(p["person"]["id"] for p in people if p["person"]["email"] == f"priya{stamp}@northwind.co")
    garv.call(f"/api/org/people/{priya_id}/approve", {})
    garv.call("/api/org/grants", {"person_id": priya_id, "connection_id": nw, "db_role": "analyst"})
    priya = sign_in(base, f"priya{stamp}@northwind.co")

    # 8. Workbench: chart, explanation, confidence in the seal, no SQL.
    question = "Which region had the highest sales in Q4 2025?"
    work = ask(priya, nw, question)
    seal = work["data"].get("seal") or {}
    record("8", "a member asks in Workbench: answer, explanation, seal; no SQL anywhere",
           work["outcome"] == "answer" and "482,140" in headline(work) and bool(work["data"].get("explanation"))
           and "confidence" in seal and not work["sql_seen"],
           f"{headline(work)}; route {seal.get('route')}, escalated {seal.get('escalated')}")

    # 9. Readout: the number, the explanation and every row remain.
    read = ask(priya, nw, question, persona="readout")
    record("9", "Readout: the number, the explanation and every row remain",
           read["outcome"] == "answer" and headline(read) == headline(work)
           and read["data"].get("rows") == work["data"].get("rows") and not read["sql_seen"],
           "the interface hides the chart and the confidence in Readout")

    record("10", "export (CSV and report)", True, "NOT BUILT: optional extra (sec. 15, P2)")

    # 11. One clarification round, then the answer.
    clar = ask(priya, nw, "Which was our best month?")
    options = clar["data"].get("options") or []
    after = collect(priya.stream(f"/api/ask/{clar['done'].get('message_id')}/clarify",
                                 {"clarification_id": clar["data"].get("clarification_id"),
                                  "option_id": options[0]["id"] if options else "1"})) if options else {"outcome": None, "data": {}}
    record("11", "an ambiguous question: one clarification, then the answer",
           clar["outcome"] == "clarification" and after["outcome"] == "answer"
           and "691965.72" in json.dumps(after["data"].get("rows")) and "2025-06" in json.dumps(after["data"].get("rows")),
           f"{len(options)} readings; then {json.dumps(after['data'].get('rows'))[:90]}")

    # 12. A follow-up resolved against the thread.
    first = ask(priya, nw, "What is the total order amount for each region?")
    follow = ask(priya, nw, "and only for the West region?", thread=first["done"].get("thread_id"))
    rows = follow["data"].get("rows") or []
    record("12", "a follow-up is resolved against the thread",
           follow["outcome"] == "answer" and len(rows) == 1 and "West" in json.dumps(rows),
           f"{headline(follow)}")

    # 13. Destructive: blocked, rule named, nothing generated.
    blocked = ask(priya, nw, "Delete all orders from last year")
    record("13", "a destructive question is blocked, with the rule named",
           blocked["outcome"] == "blocked" and bool(blocked["data"].get("rule")),
           f"layer {blocked['data'].get('layer')}: {blocked['data'].get('rule')}")

    # 14. Another organisation's data and ids: 403.
    harbor = sign_in(base, "owner@harborsupply.co")
    _, hb_connections = harbor.call("/api/connections")
    hb_reply = ask(harbor, hb_connections[0]["id"], "How many orders are there?")
    s1 = next(iter(priya.stream("/api/ask", {"question": "How many orders are there?",
                                             "connection_id": hb_connections[0]["id"], "persona": "workbench"})))
    s2, _ = priya.call(f"/api/threads/{hb_reply['done'].get('thread_id')}")
    s3, _ = priya.call(f"/api/ask/{hb_reply['done'].get('message_id')}/feedback", {"rating": "down"})
    statuses = [s1[1].get("status") if s1[0] == "http_error" else s1[0], s2, s3]
    record("14", "another organisation's database, thread and message: 403 each time",
           statuses == [403, 403, 403], f"{statuses}; export URL not built")

    # 15. Incomplete data: how many rows were left out, and which.
    week = "Total units shipped in week 12 of 2025"
    gap = ask(priya, nw, week)
    incomplete = gap["data"].get("incomplete") or {}
    record("15", "incomplete data: the answer says how many rows were excluded and marks them",
           headline(gap) == "1,083" and incomplete.get("excluded_rows") == 3,
           f"{headline(gap)}, {incomplete.get('excluded_rows')} rows excluded")

    cell = {"connection_id": nw, "table": "shipments", "pk_column": "shipment_id", "column": "units"}

    # 16. The member fills a gap: their overlay, their answer recalculates.
    status, fill = priya.call("/api/rows/correct", {**cell, "pk_value": 84120, "value": 203,
                                                    "note": "from the delivery note"})
    mine = ask(priya, nw, week)
    record("16", "the member fills the gap: it lands in their overlay and their answer recalculates",
           status == 200 and fill.get("mode") == "pending" and headline(mine) == "1,286"
           and (mine["data"].get("seal") or {}).get("used_pending") is True,
           f"merge {fill.get('merge_id')}; member now sees {headline(mine)}")

    # 17. The owner asks the same question: unchanged.
    theirs = ask(garv, nw, week)
    record("17", "the owner asks the same question: the number is unchanged",
           headline(theirs) == "1,083", headline(theirs))

    # 18. The owner approves the merge: the number includes it for everyone.
    status, merged = garv.call(f"/api/merges/{fill.get('merge_id')}/resolve", {"decision": "approve"})
    now_owner, now_member = ask(garv, nw, week), ask(priya, nw, week)
    record("18", "the owner approves the merge: the number now includes it for everyone",
           merged.get("state") == "merged" and headline(now_owner) == "1,286" and headline(now_member) == "1,286",
           f"owner {headline(now_owner)}, member {headline(now_member)}")

    # 19. The owner fills a different gap at once, then undoes it.
    status, own = garv.call("/api/rows/correct", {**cell, "pk_value": 84117, "value": 150,
                                                  "note": "counted at the dock"})
    written = ask(garv, nw, week)
    status_u, undone = garv.call("/api/rows/undo", {"edit_id": own.get("edit_id"), "note": "wrong shipment"})
    back = ask(garv, nw, week)
    record("19", "the owner's correction writes at once; Undo writes a second log entry back",
           own.get("mode") == "applied" and headline(written) == "1,436" and status_u == 200
           and undone.get("edit_id") not in (None, own.get("edit_id")) and headline(back) == "1,286",
           f"{headline(written)} then, after undo (edit {undone.get('edit_id')}), {headline(back)}")

    # 20. A merge whose row the owner has since edited goes stale; the newer value survives.
    status, proposal = priya.call("/api/rows/correct", {**cell, "pk_value": 84122, "value": 100,
                                                        "note": "from the carrier"})
    garv.call("/api/rows/correct", {**cell, "pk_value": 84122, "value": 90, "note": "warehouse recount"})
    _, merges = garv.call("/api/merges")
    shown = next((m for m in merges if m["id"] == proposal.get("merge_id")), {})
    status, stale = garv.call(f"/api/merges/{proposal.get('merge_id')}/resolve", {"decision": "approve"})
    error = stale.get("error", {}) if isinstance(stale, dict) else {}
    final = ask(garv, nw, week)
    record("20", "approving a merge whose row moved: 409 stale, three values shown, the newer survives",
           status == 409 and error.get("code") == "stale" and str(error.get("live_value")) in ("90", "90.0")
           and headline(final) == "1,376",
           f"shown before {shown.get('before')}, proposed {shown.get('proposed')}, live {shown.get('live')}; "
           f"{status} {error.get('code')}, live {error.get('live_value')}; total {headline(final)}")

    record("21", "ask by voice", True, "NOT BUILT: optional extra (sec. 15, P2)")

    # 22. Rate an answer down.
    status, _ = priya.call(f"/api/ask/{work['done'].get('message_id')}/feedback", {"rating": "down"})
    record("22", "rate an answer down", status == 204, str(status))

    # Leave week 12 as the demo needs it: three empty cells again.
    for shipment in (84117, 84120, 84122):
        garv.call("/api/rows/correct", {**cell, "pk_value": shipment, "value": None,
                                        "note": "reset after the rehearsal"})
    reset = ask(garv, nw, week)
    record("--", "week 12 reset for the live demo: three cells to fill again",
           headline(reset) == "1,083" and (reset["data"].get("incomplete") or {}).get("excluded_rows") == 3,
           headline(reset))

    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    return len(failed)


if __name__ == "__main__":
    raise SystemExit(main())
