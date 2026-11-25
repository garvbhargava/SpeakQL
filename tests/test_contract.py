"""The contract test (§10, §14.1 "Contract").

Every route in §10 exists with its method, and nothing else is served: under
/api/ exactly the §10 routes, and outside it only FastAPI's own /docs and
/openapi.json. Every request and response has exactly the fields §10 names,
read from the application's own OpenAPI document -- the same document the
frontend is built against -- and every event of the answer stream has the
fields §10.6 names.

Two routes of §10 are deliberately absent: POST /api/ask/voice and
GET /api/ask/{message_id}/export are step 6 (P2, §15 phase 7). This test
asserts that they are absent, rather than stubbing them: a route that
answered 501 would be a fake answer (CLAUDE.md rule 6), and is not in §10.7.
When step 6 builds them, they move from DEFERRED into CONTRACT.

Agreed additions to §10, recorded for the spec update at step 9: `thread_id`
in `done`, and `layer` and `live_value` in the error envelope. And decision D10
(docs/decisions.md, 24 Nov 2026), the step-4b contract gaps: the fields marked
"D10" below, each pinned here like the rest of §10. And D16 (25 Nov 2026):
`live_value` in the resolve request, the value an owner applying anyway was
shown.
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("SECRET_KEY", "test-only-key")
os.environ.setdefault("ENCRYPTION_KEY", "test-only-encryption-key")
for var in ("META_DSN", "RO_DSN", "WRITE_DSN", "EDITS_DSN", "UPLOADS_DSN"):
    os.environ.setdefault(var, "sqlite+pysqlite:///:memory:")

SSE = "text/event-stream"
NO_CONTENT = 204

# (method, path): (request fields, response fields). A set is an object's
# fields; [set] is a list of such objects; SSE is the answer stream; 204 is no
# body. Request None means no body. "?" fields are optional in §10 and are
# still declared, so they are listed.
CONTRACT: dict[tuple[str, str], tuple] = {
    # 10.1 Authentication
    ("POST", "/api/auth/signup"): ({"email", "invite_token"},
                                   {"first_user", "personal", "domain", "organisation", "grants"}),
    ("POST", "/api/auth/verify"): ({"email", "code", "role_choice"},
                                   {"access_token", "refresh_token", "person", "organisation"}),
    ("POST", "/api/auth/login/request-otp"): ({"email"}, {"sent", "ttl_seconds", "resend_after"}),
    ("POST", "/api/auth/login/verify"): ({"email", "code"},
                                         {"access_token", "refresh_token", "person", "organisation"}),
    ("POST", "/api/auth/refresh"): ({"refresh_token"}, {"access_token"}),
    ("POST", "/api/auth/logout"): (None, NO_CONTENT),
    ("GET", "/api/auth/me"): (None, {"person", "organisation", "grants", "persona"}),
    # 10.2 Organisation
    ("GET", "/api/org"): (None, {"organisation", "database_count", "people_count", "open_merges"}),
    ("GET", "/api/org/people"): (None, [{"person", "product_role", "state", "grants"}]),
    ("POST", "/api/org/invitations"): ({"email", "grants"}, {"invitation", "expires_at"}),
    ("POST", "/api/org/people/{person_id}/approve"): (None, {"person"}),
    ("POST", "/api/org/grants"): ({"person_id", "connection_id", "db_role"}, {"grant"}),
    ("DELETE", "/api/org/grants/{grant_id}"): (None, NO_CONTENT),
    ("GET", "/api/org/access"): (None, {"people", "connections", "grid"}),
    ("POST", "/api/org/tables/readonly"): ({"connection_id", "table", "read_only"},
                                           {"table", "editable"}),
    # 10.3 Databases, uploads and schema
    ("GET", "/api/connections"): (None, [{"id", "name", "origin", "table_count", "row_count",
                                          "db_role", "editable"}]),
    ("POST", "/api/connections"): ({"name", "host", "port", "database", "user", "password"},
                                   {"connection", "checks"}),
    ("POST", "/api/datasets/preview"): ({"file", "destination"},           # D10, gap 14
                                        {"columns", "inferred_types",
                                         "suggested_name", "warnings",
                                         "row_count",                       # D10, gap 13
                                         "created_object", "refused"}),     # D10, gap 14
    ("POST", "/api/datasets"): ({"file", "destination"}, {"dataset", "created_object",
                                                          "rows_loaded", "type_report",
                                                          "reindexed"}),
    ("GET", "/api/schema/{connection_id}"): (None, {"tables"}),
    # 10.4 Asking
    ("POST", "/api/ask"): ({"question", "connection_id", "thread_id", "persona"}, SSE),
    ("POST", "/api/ask/{message_id}/clarify"): ({"clarification_id", "option_id"}, SSE),
    ("POST", "/api/ask/{message_id}/feedback"): ({"rating", "comment"}, NO_CONTENT),
    ("GET", "/api/threads"): (None, [{"id", "title", "updated_at",
                                      "connection_id"}]),                 # D10, gap 9
    ("GET", "/api/threads/{thread_id}"): (None, {"thread", "messages"}),
    # 10.5 Corrections and merges
    ("POST", "/api/rows/correct"): ({"connection_id", "table", "pk_column", "pk_value",
                                     "column", "value", "note"},
                                    {"row", "mode", "edit_id", "merge_id", "recalculated"}),
    ("POST", "/api/rows/undo"): ({"edit_id", "note"}, {"row", "edit_id", "recalculated"}),
    ("GET", "/api/merges"): (None, [{"id", "table", "row_key", "before", "proposed", "live",
                                     "note", "member", "state", "raised_at",
                                     # D10, gaps 7 and 8
                                     "column", "pk_column", "pk_value", "connection_id",
                                     "connection_name", "reason", "decided_at"}]),
    ("POST", "/api/merges/{merge_id}/resolve"): ({"decision", "reason",
                                                  "live_value"},       # D16
                                                 {"state", "live_value"}),
    ("GET", "/api/health"): (None, {"status", "models_ready", "fallback_reachable", "version"}),
}

# In §10, deferred to step 6 (§15 phase 7, P2). Asserted absent.
DEFERRED = {("POST", "/api/ask/voice"), ("GET", "/api/ask/{message_id}/export")}

OUTSIDE_API = {("GET", "/docs"), ("GET", "/openapi.json")}

# §10.6, with the agreed `thread_id` in done.
EVENTS = {
    "StageEvent": {"step", "name"},
    "ClarificationEvent": {"clarification_id", "options"},
    "BlockedEvent": {"rule", "layer", "statement_kind"},
    "RefusalEvent": {"reason", "would_need"},
    "AnswerEvent": {"headline", "rows", "truncated", "incomplete", "chart",
                    "explanation", "seal", "pending_cells"},              # D10, gap 2
    "ErrorEvent": {"code", "message", "retryable"},
    "DoneEvent": {"message_id", "latency_ms", "thread_id"},
    "Seal": {"route", "confidence", "escalated", "latency_ms", "row_count",
             "used_pending", "truncated"},
    "Incomplete": {"excluded_rows", "column",
                   "table", "pk_column", "rows", "pending_cells"},     # D10, gaps 1 and 2
    "PendingCell": {"row", "column"},                                   # D10, gap 2
}

# Shapes inside §10 responses that D10 extends, pinned the same way.
NESTED = {
    "SchemaTable": {"name", "columns", "is_public", "editable",
                    "primary_key", "read_only", "not_editable_because"},  # D10, gaps 4 and 5
    "ThreadOut": {"id", "title", "updated_at", "connection_id"},           # D10, gap 9
    "MessageOut": {"id", "question", "resolved_question", "answer", "created_at",
                   "latency_ms"},                                          # D10, gap 10
    "StoredOutcome": {"event", "data"},                                    # D10, gap 10
}


@pytest.fixture(scope="module")
def app():
    from app.main import app as application  # noqa: PLC0415
    return application


@pytest.fixture(scope="module")
def spec(app):
    return app.openapi()


def _served(app) -> set[tuple[str, str]]:
    served = set()
    for route in app.routes:
        for method in getattr(route, "methods", None) or ():
            if method != "HEAD":
                served.add((method, route.path))
    return served


def _schema(spec, node: dict) -> dict:
    """Follow $ref (and a single-element allOf/anyOf) to the object schema."""
    while True:
        if "$ref" in node:
            node = spec["components"]["schemas"][node["$ref"].split("/")[-1]]
        elif "allOf" in node and len(node["allOf"]) == 1:
            node = node["allOf"][0]
        else:
            return node


def test_exactly_the_section_10_routes_are_served(app):
    served = _served(app)
    under_api = {(m, p) for m, p in served if p.startswith("/api/")}
    assert under_api == set(CONTRACT), (
        f"missing: {sorted(set(CONTRACT) - under_api)}; "
        f"not in §10: {sorted(under_api - set(CONTRACT))}")
    assert served - under_api == OUTSIDE_API


def test_voice_and_export_are_absent_until_step_6(app):
    served = _served(app)
    assert not (DEFERRED & served)
    assert not any("voice" in p or "export" in p for _, p in served)


@pytest.mark.parametrize("method,path", sorted(CONTRACT))
def test_each_request_has_exactly_the_section_10_fields(spec, method, path):
    expected, _ = CONTRACT[(method, path)]
    operation = spec["paths"][path][method.lower()]
    body = operation.get("requestBody")
    if expected is None:
        assert body is None, f"{method} {path} takes no body in §10"
        return
    content = body["content"]
    media = "application/json" if "application/json" in content else "multipart/form-data"
    schema = _schema(spec, content[media]["schema"])
    assert set(schema["properties"]) == expected


@pytest.mark.parametrize("method,path", sorted(CONTRACT))
def test_each_response_has_exactly_the_section_10_fields(spec, method, path):
    _, expected = CONTRACT[(method, path)]
    responses = spec["paths"][path][method.lower()]["responses"]
    if expected == NO_CONTENT:
        assert "204" in responses
        assert not responses["204"].get("content")
        return
    ok = responses.get("200") or responses.get("201")
    assert ok is not None, f"{method} {path} has no success response"
    if expected == SSE:
        assert SSE in ok["content"]
        return
    schema = _schema(spec, ok["content"]["application/json"]["schema"])
    if isinstance(expected, list):
        assert schema["type"] == "array"
        schema = _schema(spec, schema["items"])
        expected = expected[0]
    assert set(schema["properties"]) == expected


@pytest.mark.parametrize("model,fields", sorted(EVENTS.items()))
def test_each_stream_event_has_exactly_the_section_10_6_fields(model, fields):
    from api import schemas  # noqa: PLC0415
    assert set(getattr(schemas, model).model_fields) == fields


@pytest.mark.parametrize("model,fields", sorted(NESTED.items()))
def test_each_nested_shape_has_exactly_its_fields(model, fields):
    from api import schemas  # noqa: PLC0415
    assert set(getattr(schemas, model).model_fields) == fields


def test_the_error_envelope_is_section_10_7():
    from api import schemas  # noqa: PLC0415
    assert set(schemas.ErrorOut.model_fields) == {"error"}
    assert set(schemas.ErrorBody.model_fields) == {
        "code", "message", "rule", "retry_after",  # §10.7
        "layer", "live_value",                     # agreed additions
    }


def test_no_shape_has_a_field_for_sql():
    """§10.6 (v6.1): nothing the API defines could carry the generated SQL."""
    from pydantic import BaseModel  # noqa: PLC0415

    from api import schemas  # noqa: PLC0415
    for name in dir(schemas):
        model = getattr(schemas, name)
        if isinstance(model, type) and issubclass(model, BaseModel):
            for field in model.model_fields:
                assert "sql" not in field.lower(), f"{name}.{field}"
                assert field not in ("statement", "query"), f"{name}.{field}"
