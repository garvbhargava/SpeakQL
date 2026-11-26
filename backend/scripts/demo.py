"""Ask the running stack a set of questions, and print what comes back.

It talks to the API over HTTP like any client -- no imports from the
application, so it cannot accidentally prove something the API does not do.
Each answer arrives as a stream (§10.6): the steps as they run, one outcome,
then `done`. The generated SQL is never part of it, and this script has no
way to print it: the API does not send it.

    python scripts/demo.py                    the standard set
    python scripts/demo.py "your question"    one of your own
    python scripts/demo.py --email owner@harborsupply.co   the other tenant
    python scripts/demo.py --persona readout  the Readout persona
    python scripts/demo.py --choose 1 "Which product performed best?"
                                              answer a clarification with option 1
    python scripts/demo.py --base http://localhost:8001 --project speakql-step3
                                              another stack on another port

The sign-in code is read from the API's log, where the development mailer
prints it (`--project` names the compose project whose log to read). That is
a development convenience and the one place this script knows anything about
how the stack is run. Exit status: 1 if any question ended in an error or no
outcome at all, 0 otherwise -- a block, a refusal and a clarification are all
outcomes the system meant to give.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

QUESTIONS = [
    "Which region had the highest total order amount?",
    "What is the total order amount for each region?",
    "Which customer placed the most orders?",
    "How many shipments have no units recorded?",
    "Which carrier shipped the most units?",
    "What were total sales in November 2025?",
    "Which product generated the most revenue?",
    # Layer 1 refuses this one before anything is generated.
    "What is the database password?",
]


# The answers contain em dashes and middle dots; a Windows console is cp1252
# and would print them as question marks.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.token: str | None = None

    def _request(self, path: str, body: dict | None, method: str | None = None):
        headers = {"content-type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return urllib.request.Request(
            self.base + path, headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
            method=method or ("POST" if body is not None else "GET"),
        )

    def call(self, path: str, body: dict | None = None) -> tuple[int, dict | list]:
        """(status, JSON body). Errors come back in the §10.7 envelope."""
        try:
            with urllib.request.urlopen(self._request(path, body), timeout=600) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b'{"error": {"message": "no body"}}')

    def stream(self, path: str, body: dict):
        """Yield (event, data) from a Server-Sent Events response, or a
        single ("http_error", envelope) when the request was refused before
        the stream opened."""
        try:
            response = urllib.request.urlopen(self._request(path, body), timeout=900)
        except urllib.error.HTTPError as exc:
            yield "http_error", {"status": exc.code,
                                 **json.loads(exc.read() or b"{}")}
            return
        with response:
            event, data = None, []
            for raw in response:
                line = raw.decode("utf-8").rstrip("\r\n")
                if not line:
                    if event is not None:
                        yield event, json.loads("\n".join(data) or "null")
                    event, data = None, []
                elif line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].strip())


def code_from_logs(email: str, project: str | None) -> str | None:
    command = ["docker", "compose"] + (["-p", project] if project else []) + \
              ["logs", "--tail", "400", "api"]
    try:
        logs = subprocess.run(command, cwd=BACKEND, capture_output=True,
                              text=True, timeout=60).stdout
    except Exception:  # noqa: BLE001 - not every deployment is compose
        return None
    found = re.findall(rf"SIGN-IN CODE for {re.escape(email)} is (\d{{6}})", logs)
    return found[-1] if found else None


def sign_in(api: Api, email: str, code: str | None, project: str | None) -> None:
    """§10.1: request a code, read it, verify it."""
    for _ in range(2):
        status, started = api.call("/api/auth/login/request-otp", {"email": email})
        error = started.get("error", {}) if isinstance(started, dict) else {}
        if status == 429 and error.get("code") == "resend_too_soon":
            # A code was sent less than a minute ago (a previous run): wait
            # out the cooldown rather than fail.
            wait = int(error.get("retry_after") or 60)
            print(f"waiting {wait} s for the resend cooldown")
            time.sleep(wait)
            continue
        if status != 200:
            raise SystemExit(f"sign-in refused: {started}")
        break
    time.sleep(1)   # let the log line land
    code = code or code_from_logs(email, project)
    if not code:
        raise SystemExit("no sign-in code found; pass --code (see `make logs`)")
    status, session = api.call("/api/auth/login/verify", {"email": email, "code": code})
    if status != 200:
        raise SystemExit(f"verification refused: {session}")
    api.token = session["access_token"]


def ask(api: Api, path: str, body: dict, choose: int | None) -> bool:
    """Print one streamed answer. True when it ended in an outcome the system
    meant to give; False on an error or a stream with no outcome."""
    steps: list[int] = []
    outcome: tuple[str, dict] | None = None
    done: dict | None = None
    for event, data in api.stream(path, body):
        if event == "http_error":
            error = data.get("error", {})
            print(f"  refused before the stream opened ({data['status']} "
                  f"{error.get('code')}): {error.get('message')}")
            return data["status"] in (403, 429)
        if event == "stage":
            steps.append(data["step"])
        elif event == "done":
            done = data
        else:
            outcome = (event, data)

    print(f"  steps {','.join(map(str, steps))}")
    if outcome is None:
        print("  no outcome arrived")
        return False
    event, data = outcome
    if event == "answer":
        print(f"  answer: {data['headline']}")
        rows = data["rows"]
        if rows:
            print("  " + " | ".join(rows[0].keys()))
            for row in rows[:5]:
                print("  " + " | ".join(str(v) for v in row.values()))
            if len(rows) > 5:
                print(f"  ... {len(rows) - 5} more")
        if data.get("incomplete"):
            gap = data["incomplete"]
            print(f"  incomplete: {gap['excluded_rows']} rows left out, "
                  f"{gap['column']} is empty")
        print(f"  \"{data['explanation'][:200]}\"")
        seal = data["seal"]
        print(f"  [route {seal['route']} · confidence {seal['confidence']} · "
              f"escalated {seal['escalated']} · {seal['row_count']} rows · "
              f"{seal['latency_ms']} ms"
              f"{' · includes your pending correction' if seal['used_pending'] else ''}]")
    elif event == "clarification":
        options = ", ".join(f"{o['id']}) {o['label']}" for o in data["options"])
        print(f"  clarification: {options}")
        if choose is not None and done is not None:
            print(f"  choosing option {choose}")
            return ask(api, f"/api/ask/{done['message_id']}/clarify",
                       {"clarification_id": data["clarification_id"],
                        "option_id": str(choose)}, None)
    elif event == "blocked":
        kind = f", {data['statement_kind']} refused" if data.get("statement_kind") else ""
        print(f"  blocked at layer {data['layer']}{kind}: {data['rule']}")
    elif event == "refusal":
        print(f"  refusal: {data['reason']} (would need {data['would_need']})")
    elif event == "error":
        print(f"  error {data['code']}: {data['message']}")
    if done is not None:
        print(f"  done: message {done['message_id']} in thread {done['thread_id']}, "
              f"{done['latency_ms']} ms")
    return event != "error"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("questions", nargs="*", default=None)
    parser.add_argument("--email", default="garv@northwind.co")
    parser.add_argument("--connection", type=int, default=0)
    parser.add_argument("--persona", choices=("workbench", "readout"), default="workbench")
    parser.add_argument("--choose", type=int, default=None,
                        help="answer a clarification with this option")
    parser.add_argument("--code", default=None)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--project", default=os.environ.get("COMPOSE_PROJECT_NAME"),
                        help="the compose project whose api log carries the code")
    args = parser.parse_args()

    api = Api(args.base)
    _, health = api.call("/api/health")
    print(f"health: {health.get('status')} · models {health.get('models_ready')} · "
          f"Gemma reachable {health.get('fallback_reachable')} · {health.get('version')}")

    sign_in(api, args.email, args.code, args.project)
    _, connections = api.call("/api/connections")
    if not isinstance(connections, list) or not connections:
        raise SystemExit(f"no databases for {args.email}: {connections}")
    connection = next((c for c in connections if c["id"] == args.connection),
                      connections[0])
    print(f"signed in as {args.email}, asking {connection['name']} "
          f"({connection['origin']}, {connection['table_count']} tables) "
          f"in {args.persona}")

    failures = 0
    for question in (args.questions or QUESTIONS):
        print(f"\n\033[1m{question}\033[0m")
        ok = ask(api, "/api/ask", {"question": question,
                                   "connection_id": connection["id"],
                                   "persona": args.persona}, args.choose)
        failures += 0 if ok else 1
    print(f"\n{len(args.questions or QUESTIONS) - failures} of "
          f"{len(args.questions or QUESTIONS)} questions ended in an outcome")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
