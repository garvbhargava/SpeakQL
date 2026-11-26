"""Reading the answer stream in tests (§10.6).

`events(response)` turns a text/event-stream body into a list of
(event, data) pairs. `outcome(response)` checks the envelope's shape --
stage events in order, exactly one terminal event, then `done` last -- and
returns the terminal event with `done` attached, so a test reads
`answer = outcome(r)` and asserts on what it cares about.
"""

from __future__ import annotations

import json

TERMINAL = {"answer", "clarification", "blocked", "refusal", "error"}


def events(response) -> list[tuple[str, dict]]:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream"), \
        response.headers["content-type"]
    found: list[tuple[str, dict]] = []
    for frame in response.text.split("\n\n"):
        if not frame.strip():
            continue
        name, data = None, []
        for line in frame.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        assert name is not None, f"a frame without an event name: {frame!r}"
        found.append((name, json.loads("\n".join(data))))
    return found


def outcome(response) -> dict:
    """The terminal event as {"event", ...its data..., "done": {...},
    "stages": [...]}, after checking the envelope."""
    stream = events(response)
    names = [name for name, _ in stream]
    terminals = [name for name in names if name in TERMINAL]
    assert len(terminals) == 1, f"expected one terminal event, got {names}"
    assert names[-1] == "done", f"done must be last: {names}"
    assert names[-2] in TERMINAL, f"the terminal event must come just before done: {names}"
    stages = [data["step"] for name, data in stream if name == "stage"]
    assert stages == sorted(stages), f"stages out of order: {stages}"
    assert stages[-1] == 12, f"step 12 runs on every path: {stages}"
    assert all(name in ("stage",) for name in names[:-2]), names
    name, data = stream[-2]
    return {"event": name, **data, "done": stream[-1][1], "stages": stages}
