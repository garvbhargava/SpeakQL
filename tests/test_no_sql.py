"""No response ever carries the generated SQL (§10.6, v6.1; CLAUDE.md rule 4).

The generated statement is kept in query_log.generated_sql for measurement
and nowhere a client can reach: not in an answer, a blocked event, an error
event, an HTTP error, a thread, or any other route's body -- for no role and
in neither persona.

How it is proved. A stub generator writes statements that carry a sentinel:
in a WHERE predicate, and in a comment -- never as a column alias, because a
select alias legitimately reaches the client as a row key, and a sentinel
there would make the test fail for a reason that is not a leak. Then every
route is driven, through every path that has a statement in hand (answer,
incomplete answer, layer-2 block, an unparseable statement whose parse error
quotes it, a database error, a clarification and its resumption), by an
owner, an analyst and a viewer, in Workbench and in Readout, and every byte
that comes back is searched for the sentinel.

The positive control: the sentinel IS in query_log.generated_sql. Without
that, a stub that never produced it would pass this test vacuously.
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.sse import events

pytestmark = pytest.mark.skipif(
    not os.environ.get("META_DSN", "").startswith("postgresql"),
    reason="needs the bootstrapped Postgres; run `make test`",
)

WAREHOUSE = "harbor_dw"
DOMAIN = "no-sql-test.example"
SENTINEL = "zz_sentinel_7f3a9c"

# Every statement has the sentinel where a statement can carry it without it
# becoming data: a predicate that matches nothing, and a comment.
STATEMENTS = {
    "answer": (f"SELECT region_name FROM public.regions "
               f"WHERE region_name <> '{SENTINEL}' /* {SENTINEL} */ ORDER BY region_name"),
    "incomplete": (f"SELECT SUM(units) AS units FROM public.shipments "
                   f"WHERE carrier <> '{SENTINEL}' /* {SENTINEL} */"),
    "blocked": f"DELETE FROM public.regions WHERE region_name = '{SENTINEL}'",
    "unparseable": f"SELECT FROM WHERE {SENTINEL} ((( /* {SENTINEL} */",
    "db_error": (f"SELECT region_name::integer AS n FROM public.regions "
                 f"WHERE region_name <> '{SENTINEL}'"),
}

QUESTIONS = {
    "answer": "which regions are there",
    "incomplete": "how many units were shipped in total",
    "blocked": "how many regions are there",
    "unparseable": "how many regions are there",
    "db_error": "list the regions as numbers",
}


class _Sentinel:
    name = "codet5-small"

    def __init__(self) -> None:
        self.sql = ""

    def generate(self, question, schema):
        from core.sql_generator import Candidate  # noqa: PLC0415
        return Candidate(self.sql, 0.99, self.name)


@pytest.fixture(scope="module")
def stack():
    from app.config import load  # noqa: PLC0415
    from app.mailer import Mailer  # noqa: PLC0415
    from app.main import app  # noqa: PLC0415
    from app.ratelimit import RateLimiter  # noqa: PLC0415
    from db.engines import Engines  # noqa: PLC0415
    from db.session import SessionFactory  # noqa: PLC0415

    settings = load()
    engines = Engines(settings)
    generator = _Sentinel()

    with TestClient(app) as client:
        app.state.settings = settings
        app.state.engines = engines
        app.state.sessions = SessionFactory(engines.meta)
        app.state.mailer = Mailer(env="test")
        app.state.limiter = RateLimiter(ask_per_hour=10_000, ask_per_org_hour=10_000,
                                        correct_per_hour=10_000)
        app.state.llm = None
        app.state.generator = generator
        app.state.retriever = None
        client.generator = generator
        yield client

    engines.dispose()


def _remove(app) -> None:
    with app.state.sessions.begin() as session:
        org_id = session.execute(
            text("SELECT id FROM organisations WHERE domain = :d"),
            {"d": DOMAIN}).scalar_one_or_none()
        if org_id is None:
            return
        mine = "(SELECT id FROM people WHERE org_id = :org)"
        theirs = "(SELECT id FROM connections WHERE org_id = :org)"
        for statement in (
            f"DELETE FROM edit_log WHERE person_id IN {mine} OR connection_id IN {theirs}",
            "DELETE FROM query_log WHERE org_id = :org",
            "DELETE FROM audit_log WHERE org_id = :org",
            f"DELETE FROM access_grants WHERE person_id IN {mine} OR granted_by IN {mine}",
            f"DELETE FROM feedback WHERE person_id IN {mine}",
            f"DELETE FROM messages WHERE person_id IN {mine}",
            f"DELETE FROM threads WHERE person_id IN {mine}",
            "DELETE FROM invitations WHERE org_id = :org",
            "DELETE FROM connections WHERE org_id = :org",
            "DELETE FROM people WHERE org_id = :org",
            "DELETE FROM organisations WHERE id = :org",
        ):
            session.execute(text(statement), {"org": org_id})


@pytest.fixture(scope="module")
def people(stack):
    from app.main import app  # noqa: PLC0415
    from auth import jwt_handler  # noqa: PLC0415
    from db.entities import (  # noqa: PLC0415
        AccessGrant, Connection, Organisation, Person, SchemaColumn,
    )
    from db.introspect import introspect  # noqa: PLC0415

    _remove(app)
    settings = app.state.settings
    with app.state.sessions.begin() as session:
        org = Organisation(name="No SQL Test", kind="company", domain=DOMAIN)
        session.add(org)
        session.flush()
        owner = Person(email=f"owner@{DOMAIN}", org_id=org.id,
                       product_role="owner", state="active")
        analyst = Person(email=f"analyst@{DOMAIN}", org_id=org.id,
                         product_role="member", state="active")
        viewer = Person(email=f"viewer@{DOMAIN}", org_id=org.id,
                        product_role="member", state="active")
        connection = Connection(org_id=org.id, name="harbor_no_sql",
                                kind="internal", database_name=WAREHOUSE)
        session.add_all([owner, analyst, viewer, connection])
        session.flush()
        session.add_all([
            AccessGrant(person_id=analyst.id, connection_id=connection.id,
                        db_role="analyst", granted_by=owner.id),
            AccessGrant(person_id=viewer.id, connection_id=connection.id,
                        db_role="viewer", granted_by=owner.id),
        ])
        introspect(session, app.state.engines.tenants.read(connection),
                   connection.id, only_schemas=("public",))
        for row in session.scalars(select(SchemaColumn).where(
                SchemaColumn.connection_id == connection.id,
                SchemaColumn.table_name == "regions")):
            row.is_public = True
        ids = {"org": org.id, "connection": connection.id}
        tokens = {
            role: jwt_handler.issue_access(
                settings.secret_key, person_id=person.id, org_id=org.id,
                product_role=person.product_role, email=person.email)
            for role, person in (("owner", owner), ("analyst", analyst),
                                 ("viewer", viewer))
        }
    yield {"ids": ids, "tokens": tokens}
    _remove(app)


@pytest.fixture(scope="module")
def captured(stack, people):
    """Every response body this module provokes, with what provoked it."""
    seen: list[tuple[str, str]] = []
    connection = people["ids"]["connection"]

    def keep(label, response):
        seen.append((label, response.text))
        return response

    for role, token in people["tokens"].items():
        headers = {"Authorization": f"Bearer {token}"}
        for persona in ("workbench", "readout"):
            for path, sql in STATEMENTS.items():
                stack.generator.sql = sql
                keep(f"{role}/{persona}/{path}", stack.post("/api/ask", headers=headers, json={
                    "question": QUESTIONS[path], "connection_id": connection,
                    "persona": persona}))

            # A clarification, and its resumption with a statement in hand.
            stack.generator.sql = STATEMENTS["answer"]
            asked = keep(f"{role}/{persona}/clarification", stack.post(
                "/api/ask", headers=headers, json={
                    "question": "which region is the best", "connection_id": connection,
                    "persona": persona}))
            stream = dict(events(asked))
            if "clarification" in stream:
                keep(f"{role}/{persona}/clarify", stack.post(
                    f"/api/ask/{stream['done']['message_id']}/clarify", headers=headers,
                    json={"clarification_id": stream["clarification"]["clarification_id"],
                          "option_id": stream["clarification"]["options"][0]["id"]}))

        # Everything else a person can read back.
        threads = keep(f"{role}/threads", stack.get("/api/threads", headers=headers))
        for thread in threads.json():
            keep(f"{role}/thread", stack.get(f"/api/threads/{thread['id']}", headers=headers))
        for path in ("/api/auth/me", "/api/connections", f"/api/schema/{connection}",
                     "/api/merges", "/api/org", "/api/org/people", "/api/org/access",
                     "/api/health"):
            keep(f"{role}{path}", stack.get(path, headers=headers))
    return seen


def test_the_sentinel_reaches_no_response(captured):
    leaks = [label for label, body in captured if SENTINEL in body]
    assert not leaks, f"the generated SQL reached a client: {leaks}"


def test_every_path_was_actually_driven(captured):
    """The search above means something only if each path happened."""
    import json  # noqa: PLC0415

    terminal = {}
    for label, body in captured:
        for frame in body.split("\n\n"):
            if frame.startswith("event: ") and not frame.startswith(("event: stage",
                                                                    "event: done")):
                name = frame.split("\n")[0][7:]
                terminal.setdefault(name, []).append(label)
                if name == "answer" and '"incomplete"' in frame:
                    terminal.setdefault("incomplete", []).append(label)
    assert {"answer", "blocked", "error", "clarification", "incomplete"} <= set(terminal), terminal
    _ = json


def test_the_sql_is_kept_in_query_log(stack, people, captured):
    """The positive control: the statements were generated, and the log has
    them whole -- including the ones that were blocked."""
    from app.main import app  # noqa: PLC0415
    from db.entities import QueryLog  # noqa: PLC0415

    with app.state.sessions() as session:
        logged = session.scalars(select(QueryLog.generated_sql).where(
            QueryLog.org_id == people["ids"]["org"])).all()
    with_sentinel = [sql for sql in logged if sql and SENTINEL in sql]
    assert with_sentinel, "no statement carrying the sentinel was ever generated"
    assert STATEMENTS["blocked"] in logged
    assert STATEMENTS["answer"] in logged
