"""The correction workflow, end to end, against Postgres (§10, §21).

SQLite cannot host this test. A member's pending value lives in a table in the
`member_edits` SCHEMA, and the executor lays it over the real table with a
derived join -- neither of which SQLite has. The unit tests in
test_security.py cover what the edit validator refuses; this covers what
actually happens to the data, on the database the product runs on.

What it proves:

    an owner's correction lands in the real table immediately, with an
        edit_log row
    a member's correction does NOT touch the real table
    the member's OWN answers include their pending value, and nobody else's do
    approving a merge writes the real table
    a merge whose row moved underneath is refused as stale, not applied --
        last-write-wins here would silently destroy somebody's edit -- and
        "apply anyway" then decides it against the live value the owner was
        shown, going stale again if the row moved after that (§7.4, D16)
    the check and the write are one statement: a gap (NULL before) merges,
        two members' proposals for one cell merge once and go stale once,
        and a merge that meets an owner's uncommitted edit waits for it and
        goes stale rather than overwriting it
    an owner's undo writes a second correction back, and a cell that moved
        since is answered 409 with its live value
    a viewer cannot correct anything

It runs against harbor_dw, never the Northwind demo warehouse, and restores
the row it touched -- a test suite that leaves the demo data changed is a
test suite that breaks the demo.

    make test                      (inside the api container)
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.sse import outcome

pytestmark = pytest.mark.skipif(
    not os.environ.get("META_DSN", "").startswith("postgresql"),
    reason="needs the bootstrapped Postgres; run `make test`",
)

WAREHOUSE = "harbor_dw"
# A Harbor shipment with a real unit count, looked up when the `people`
# fixture starts: Harbor's warehouse is generated from its own seed (§11.4),
# so no shipment id is fixed there.
SHIPMENT: int | None = None
DOMAIN = "corrections-test.example"


class _FixedSQL:
    """A generator that returns one statement, so /api/ask can be driven with
    no model loaded. What is under test here is the pipeline, not the model."""

    name = "fixed-sql-stub"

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
    generator = _FixedSQL()

    with TestClient(app) as client:
        app.state.settings = settings
        app.state.engines = engines
        app.state.sessions = SessionFactory(engines.meta)
        app.state.mailer = Mailer(env="test")
        app.state.limiter = RateLimiter(ask_per_hour=1000, upload_per_org_hour=100,
                                        export_per_hour=100)
        app.state.llm = None
        app.state.generator = generator
        app.state.retriever = None
        client.generator = generator          # the test sets the SQL per call
        yield client

    engines.dispose()


def _remove_test_org(app) -> None:
    """Delete everything this module created, in dependency order.

    The logs reference people and connections WITHOUT a cascade -- deliberately,
    because an audit trail that disappears when a row is deleted is not an
    audit trail. So they are cleared explicitly here, and a previous run that
    died half way cannot block the next one.
    """
    from db.entities import Connection, MemberEdit  # noqa: PLC0415

    with app.state.sessions.begin() as session:
        org_id = session.execute(
            text("SELECT id FROM organisations WHERE domain = :d"),
            {"d": DOMAIN}).scalar_one_or_none()
        if org_id is None:
            return

        # A member's overlay tables live in the warehouse, not in the registry.
        edits = session.execute(text(
            "SELECT DISTINCT person_id, connection_id, table_name "
            "FROM member_edits WHERE connection_id IN "
            "(SELECT id FROM connections WHERE org_id = :org)"), {"org": org_id}).all()
        for person_id, connection_id, table_name in edits:
            connection = session.get(Connection, connection_id)
            if connection is None:
                continue
            from db.edits_engine import overlay_table_for  # noqa: PLC0415
            engine = app.state.engines.tenants.edits(connection)
            with engine.begin() as conn:
                conn.execute(text(
                    f"DROP TABLE IF EXISTS "
                    f"{overlay_table_for(person_id, table_name)}"))

        # In dependency order. Several columns point at people and connections
        # WITHOUT a cascade -- granted_by, decided_by, the log rows -- and that
        # is deliberate: "who granted this" and "who approved that" must not
        # vanish when somebody leaves. It does mean a test has to clean up in
        # the right order rather than relying on one DELETE.
        mine = "(SELECT id FROM people WHERE org_id = :org)"
        theirs = "(SELECT id FROM connections WHERE org_id = :org)"
        for statement in (
            f"DELETE FROM edit_log WHERE person_id IN {mine} "
            f"   OR connection_id IN {theirs}",
            "DELETE FROM query_log WHERE org_id = :org",
            "DELETE FROM audit_log WHERE org_id = :org",
            f"DELETE FROM merge_requests WHERE decided_by IN {mine} "
            f"   OR member_edit_id IN (SELECT id FROM member_edits "
            f"                         WHERE person_id IN {mine})",
            f"DELETE FROM member_edits WHERE person_id IN {mine}",
            f"DELETE FROM access_grants WHERE person_id IN {mine} "
            f"   OR granted_by IN {mine}",
            f"DELETE FROM uploaded_datasets WHERE uploaded_by IN {mine} "
            f"   OR connection_id IN {theirs}",
            f"DELETE FROM feedback WHERE person_id IN {mine}",
            f"DELETE FROM messages WHERE person_id IN {mine}",
            f"DELETE FROM threads WHERE person_id IN {mine}",
            "DELETE FROM invitations WHERE org_id = :org",
            "DELETE FROM connections WHERE org_id = :org",
            "DELETE FROM people WHERE org_id = :org",
            "DELETE FROM organisations WHERE id = :org",
        ):
            session.execute(text(statement), {"org": org_id})
    _ = MemberEdit  # cascades from people; named so the intent is visible


@pytest.fixture(scope="module")
def people(stack):
    """An organisation of its own, on harbor_dw, cleaned up afterwards."""
    from app.main import app  # noqa: PLC0415
    from auth import jwt_handler  # noqa: PLC0415
    from db.entities import (  # noqa: PLC0415
        AccessGrant, Connection, Organisation, Person,
    )

    settings = app.state.settings
    sessions = app.state.sessions
    _remove_test_org(app)          # a previous run that died half way

    with sessions.begin() as session:
        org = Organisation(name="Corrections Test", kind="company", domain=DOMAIN)
        session.add(org)
        session.flush()

        owner = Person(email=f"owner@{DOMAIN}", org_id=org.id,
                       product_role="owner", state="active")
        member = Person(email=f"member@{DOMAIN}", org_id=org.id,
                        product_role="member", state="active")
        viewer = Person(email=f"viewer@{DOMAIN}", org_id=org.id,
                        product_role="member", state="active")
        member2 = Person(email=f"member2@{DOMAIN}", org_id=org.id,
                         product_role="member", state="active")
        connection = Connection(org_id=org.id, name="harbor_test",
                                kind="internal", database_name=WAREHOUSE)
        session.add_all([owner, member, viewer, member2, connection])
        session.flush()

        session.add_all([
            AccessGrant(person_id=member.id, connection_id=connection.id,
                        db_role="analyst", granted_by=owner.id),
            AccessGrant(person_id=viewer.id, connection_id=connection.id,
                        db_role="viewer", granted_by=owner.id),
            AccessGrant(person_id=member2.id, connection_id=connection.id,
                        db_role="analyst", granted_by=owner.id),
        ])
        session.flush()

        from db.introspect import introspect  # noqa: PLC0415
        introspect(session, app.state.engines.tenants.read(connection),
                   connection.id, only_schemas=("public",))

        ids = {
            "org": org.id, "connection": connection.id,
            "owner": owner.id, "member": member.id, "viewer": viewer.id,
            "member2": member2.id,
        }
        tokens = {
            role: jwt_handler.issue_access(
                settings.secret_key, person_id=ids[role], org_id=org.id,
                product_role="owner" if role == "owner" else "member",
                email=f"{role}@{DOMAIN}")
            for role in ("owner", "member", "viewer", "member2")
        }

    global SHIPMENT  # noqa: PLW0603 - read by every helper and test below
    SHIPMENT = _a_shipment_with_units(app, ids["connection"])
    before = _units(app, ids["connection"])

    yield {"ids": ids, "tokens": tokens, "before": before}

    # Put the warehouse back, then remove the test organisation. A suite that
    # leaves the demo data changed is a suite that breaks the demo.
    _set_units(app, ids["connection"], before)
    _remove_test_org(app)


def _connection(app, connection_id: int):
    from db.entities import Connection  # noqa: PLC0415
    with app.state.sessions() as session:
        return session.get(Connection, connection_id)


def _a_shipment_with_units(app, connection_id: int) -> int:
    engine = app.state.engines.tenants.read(_connection(app, connection_id))
    with engine.connect() as conn:
        shipment = conn.execute(text(
            "SELECT min(shipment_id) FROM public.shipments WHERE units IS NOT NULL"
        )).scalar_one()
    assert shipment is not None, "harbor_dw has no shipment with units"
    return shipment


def _units(app, connection_id: int):
    engine = app.state.engines.tenants.read(_connection(app, connection_id))
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT units FROM public.shipments WHERE shipment_id = :id"),
            {"id": SHIPMENT}).scalar_one()


def _set_units(app, connection_id: int, value) -> None:
    engine = app.state.engines.tenants.write(_connection(app, connection_id))
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE public.shipments SET units = :v WHERE shipment_id = :id"),
            {"v": value, "id": SHIPMENT})


def _auth(people, role: str) -> dict:
    return {"Authorization": f"Bearer {people['tokens'][role]}"}


def _correct(stack, people, role: str, value: str):
    return stack.post("/api/rows/correct", headers=_auth(people, role), json={
        "connection_id": people["ids"]["connection"],
        "table": "shipments", "pk_column": "shipment_id",
        "pk_value": SHIPMENT, "column": "units",
        "value": value, "note": f"set by the {role} test",
    })


def _open_merges(stack, people) -> list[dict]:
    merges = stack.get("/api/merges", headers=_auth(people, "owner")).json()
    return [m for m in merges if m["state"] == "open"]


def _resolve(stack, people, merge_id: int, decision: str, **extra):
    return stack.post(f"/api/merges/{merge_id}/resolve",
                      headers=_auth(people, "owner"),
                      json={"decision": decision, **extra})


# ================================================================ owner =====

def test_an_owners_correction_lands_in_the_real_table(stack, people):
    from app.main import app  # noqa: PLC0415

    response = _correct(stack, people, "owner", "4242")
    body = response.json()

    assert response.status_code == 200, body
    assert body["mode"] == "applied"
    assert body["edit_id"] is not None
    assert body["row"]["units"] == 4242
    assert body["recalculated"] is True
    assert _units(app, people["ids"]["connection"]) == 4242

    with app.state.sessions() as session:
        logged = session.execute(text(
            "SELECT after_value FROM edit_log WHERE id = :id"
        ), {"id": body["edit_id"]}).scalar_one()
        mode = session.execute(text(
            "SELECT mode FROM query_log WHERE org_id = :org ORDER BY id DESC LIMIT 1"
        ), {"org": people["ids"]["org"]}).scalar_one()
    assert logged == "4242"
    assert mode == "correct", "a correction is logged with mode = 'correct' (§12.1)"


def test_a_viewer_cannot_correct_anything(stack, people):
    response = _correct(stack, people, "viewer", "9999")
    assert response.status_code == 403


# =============================================================== member =====

def test_a_members_correction_does_not_touch_the_real_table(stack, people):
    from app.main import app  # noqa: PLC0415

    before = _units(app, people["ids"]["connection"])
    response = _correct(stack, people, "member", "777")
    body = response.json()

    assert response.status_code == 200, body
    assert body["mode"] == "pending"
    assert body["merge_id"] is not None
    assert body["row"]["units"] == "777", "the member is shown their own value"
    assert _units(app, people["ids"]["connection"]) == before, \
        "a member's correction reached the real table"


def test_the_member_sees_their_own_pending_value_and_nobody_else_does(stack, people):
    """The overlay, through the actual /api/ask path.

    The same statement, asked by two people, must return different numbers --
    the member's pending value for them, the real one for the owner. If this
    ever returns the same number for both, either the overlay is dead or it is
    leaking into everyone's answers, and both are serious.
    """
    stack.generator.sql = (
        f"SELECT units FROM public.shipments WHERE shipment_id = {SHIPMENT}")
    body = {"question": f"How many units were on shipment {SHIPMENT}?",
            "connection_id": people["ids"]["connection"], "persona": "workbench"}

    member = outcome(stack.post("/api/ask", headers=_auth(people, "member"), json=body))
    owner = outcome(stack.post("/api/ask", headers=_auth(people, "owner"), json=body))

    assert member.get("rows") == [{"units": 777}], member
    assert owner.get("rows") == [{"units": 4242}], owner
    assert member["seal"]["used_pending"] is True
    assert owner["seal"]["used_pending"] is False


def test_the_members_answer_marks_their_own_pending_cell(stack, people):
    """D10, gap 2: where a row carries the key and the corrected column, the
    cell holding the member's pending value is named. The owner's is not."""
    stack.generator.sql = (
        f"SELECT shipment_id, units FROM public.shipments WHERE shipment_id = {SHIPMENT}")
    body = {"question": f"Units on shipment {SHIPMENT}, by shipment",
            "connection_id": people["ids"]["connection"], "persona": "workbench"}

    member = outcome(stack.post("/api/ask", headers=_auth(people, "member"), json=body))
    owner = outcome(stack.post("/api/ask", headers=_auth(people, "owner"), json=body))

    assert member["rows"] == [{"shipment_id": SHIPMENT, "units": 777}], member
    assert member["pending_cells"] == [{"row": 0, "column": "units"}]
    assert owner["pending_cells"] == []


def test_approving_the_merge_writes_the_real_table(stack, people):
    from app.main import app  # noqa: PLC0415

    open_merges = _open_merges(stack, people)
    assert open_merges, "the member's correction raised no merge request"
    item = open_merges[0]
    assert item["row_key"] == f"shipment_id={SHIPMENT}"
    assert (item["proposed"], item["live"]) == ("777", "4242")
    # D10, gap 7: the cell and its database, as fields.
    assert (item["column"], item["pk_column"], item["pk_value"]) == \
        ("units", "shipment_id", str(SHIPMENT))
    assert item["connection_id"] == people["ids"]["connection"]
    assert item["connection_name"]
    assert (item["reason"], item["decided_at"]) == (None, None), "still open"

    decided = _resolve(stack, people, item["id"], "approve")
    assert decided.status_code == 200, decided.text
    assert decided.json()["state"] == "merged"
    assert _units(app, people["ids"]["connection"]) == 777


# ============================================================ staleness =====

def test_a_merge_whose_row_moved_is_refused_not_applied(stack, people):
    """Last-write-wins here would silently destroy the owner's change. The
    merge is refused with 409 and the live value, marked stale, and the owner
    is shown all three values."""
    from app.main import app  # noqa: PLC0415

    _correct(stack, people, "member", "555")          # member proposes 555
    _correct(stack, people, "owner", "888")           # owner changes it first

    open_merges = _open_merges(stack, people)
    assert open_merges
    decided = _resolve(stack, people, open_merges[0]["id"], "approve")

    assert decided.status_code == 409, decided.text
    error = decided.json()["error"]
    assert error["code"] == "stale"
    assert error["live_value"] == "888"
    assert _units(app, people["ids"]["connection"]) == 888, \
        "a stale merge overwrote the owner's value"

    merges = stack.get("/api/merges", headers=_auth(people, "owner")).json()
    stale = next(m for m in merges if m["id"] == open_merges[0]["id"])
    assert stale["state"] == "stale"
    assert (stale["proposed"], stale["live"]) == ("555", "888")


def test_apply_anyway_decides_a_stale_request_against_the_live_value(stack, people):
    """§10.5: allowed only on a stale request. A new request is raised
    against the live value the owner was shown (D16) and approved in the
    owner's name."""
    from app.main import app  # noqa: PLC0415

    merges = stack.get("/api/merges", headers=_auth(people, "owner")).json()
    stale = next(m for m in merges if m["state"] == "stale")
    assert _resolve(stack, people, stale["id"], "apply_anyway").status_code == 400, \
        "apply anyway without the value the owner was shown"
    applied = _resolve(stack, people, stale["id"], "apply_anyway",
                       live_value=stale["live"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["state"] == "merged"
    assert _units(app, people["ids"]["connection"]) == 555

    # Not on an open request: there it is simply "approve".
    _correct(stack, people, "member", "556")
    open_one = _open_merges(stack, people)[0]
    assert _resolve(stack, people, open_one["id"], "apply_anyway",
                    live_value="556").status_code == 400
    assert _resolve(stack, people, open_one["id"], "reject").json()["state"] == "rejected"


def test_a_rejection_tells_the_member_why_and_when(stack, people):
    """D10, gap 8 (§7.4 step 5): the member's own list carries the reason
    and the time of the decision."""
    _correct(stack, people, "member", "557")
    open_one = _open_merges(stack, people)[0]
    rejected = stack.post(f"/api/merges/{open_one['id']}/resolve",
                          headers=_auth(people, "owner"),
                          json={"decision": "reject", "reason": "the manifest says 555"})
    assert rejected.json()["state"] == "rejected"

    mine = stack.get("/api/merges", headers=_auth(people, "member")).json()
    item = next(m for m in mine if m["id"] == open_one["id"])
    assert item["state"] == "rejected"
    assert item["reason"] == "the manifest says 555"
    assert item["decided_at"] is not None


# ================================================================= undo =====

def test_an_owners_undo_writes_a_second_correction_back(stack, people):
    """§10.5, §12.4: append-only -- both rows stay, the second pointing at
    the first."""
    from app.main import app  # noqa: PLC0415

    before = _units(app, people["ids"]["connection"])
    first = _correct(stack, people, "owner", "1234").json()
    undone = stack.post("/api/rows/undo", headers=_auth(people, "owner"),
                        json={"edit_id": first["edit_id"], "note": "typo"})
    assert undone.status_code == 200, undone.text
    assert undone.json()["row"]["units"] == before
    assert _units(app, people["ids"]["connection"]) == before

    with app.state.sessions() as session:
        undo_of = session.execute(text(
            "SELECT undo_of FROM edit_log WHERE id = :id"),
            {"id": undone.json()["edit_id"]}).scalar_one()
    assert undo_of == first["edit_id"]


def test_an_undo_after_the_cell_moved_is_409_and_writes_nothing(stack, people):
    from app.main import app  # noqa: PLC0415

    first = _correct(stack, people, "owner", "2000").json()
    _correct(stack, people, "owner", "2001")
    refused = stack.post("/api/rows/undo", headers=_auth(people, "owner"),
                         json={"edit_id": first["edit_id"]})
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["live_value"] == "2001"
    assert _units(app, people["ids"]["connection"]) == 2001


def test_only_an_owner_undoes_and_only_their_own(stack, people):
    member_edit = _correct(stack, people, "member", "3000").json()
    assert stack.post("/api/rows/undo", headers=_auth(people, "member"),
                      json={"edit_id": 1}).status_code == 403
    # A merge request id is not an edit the owner wrote.
    assert stack.post("/api/rows/undo", headers=_auth(people, "owner"),
                      json={"edit_id": 10**9}).status_code == 403
    _resolve(stack, people, member_edit["merge_id"], "reject")


# ===================================== one statement checks and writes =====
# §7.4 and §14.1 "Merge and staleness". These run last: each sets the cell to
# a known value first, and the module fixture restores it at the end.

def _wait_for_a_lock_wait(engine, seconds: float = 10.0) -> bool:
    """True once some session on this database is waiting for a row lock."""
    import time  # noqa: PLC0415

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with engine.connect() as conn:
            waiting = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )).scalar_one()
        if waiting:
            return True
        time.sleep(0.1)
    return False


def test_a_gap_with_a_null_before_value_merges(stack, people):
    """Filling a gap: the before value is NULL, and NULL = NULL is not true
    in SQL. IS NOT DISTINCT FROM is what lets it merge cleanly."""
    from app.main import app  # noqa: PLC0415

    _set_units(app, people["ids"]["connection"], None)
    raised = _correct(stack, people, "member", "203").json()
    decided = _resolve(stack, people, raised["merge_id"], "approve")

    assert decided.status_code == 200, decided.text
    assert decided.json()["state"] == "merged"
    assert _units(app, people["ids"]["connection"]) == 203


def test_two_members_proposing_for_one_cell_merge_once(stack, people):
    """Both raised against the same before value: the first approval merges,
    the second finds the cell moved and goes stale, with the first's value."""
    from app.main import app  # noqa: PLC0415

    _set_units(app, people["ids"]["connection"], 300)
    first = _correct(stack, people, "member", "301").json()["merge_id"]
    second = _correct(stack, people, "member2", "302").json()["merge_id"]

    assert _resolve(stack, people, first, "approve").json()["state"] == "merged"
    refused = _resolve(stack, people, second, "approve")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "stale"
    assert refused.json()["error"]["live_value"] == "301"
    assert _units(app, people["ids"]["connection"]) == 301


def test_a_merge_waits_for_an_uncommitted_owner_edit_then_goes_stale(stack, people):
    """Two real database sessions (§14.1, v6.1). The owner's edit holds the
    row and has not committed when the merge runs. The merge's one statement
    waits on the row lock, then sees the committed edit and writes nothing.
    Reading first and writing after, the merge would read the old value,
    wait, and then overwrite the owner's edit."""
    import threading  # noqa: PLC0415

    from app.main import app  # noqa: PLC0415

    connection_id = people["ids"]["connection"]
    _set_units(app, connection_id, 400)
    merge_id = _correct(stack, people, "member", "401").json()["merge_id"]

    engine = app.state.engines.tenants.write(_connection(app, connection_id))
    result: dict = {}
    with engine.connect() as owner:
        edit = owner.begin()
        owner.execute(text("UPDATE public.shipments SET units = 450 "
                           "WHERE shipment_id = :id"), {"id": SHIPMENT})
        worker = threading.Thread(
            target=lambda: result.update(response=_resolve(stack, people, merge_id, "approve")))
        worker.start()
        waited = _wait_for_a_lock_wait(engine)
        edit.commit()
    worker.join(timeout=30)

    assert waited, "the merge never waited on the owner's uncommitted edit"
    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "stale"
    assert response.json()["error"]["live_value"] == "450"
    assert _units(app, connection_id) == 450, "the merge overwrote the owner's edit"


def test_apply_anyway_against_a_value_that_moved_again_goes_stale_again(stack, people):
    """§7.4 step 4: the fresh request is raised against the value the owner
    was shown. If the row moved after that, nothing is overwritten."""
    from app.main import app  # noqa: PLC0415

    connection_id = people["ids"]["connection"]
    _set_units(app, connection_id, 500)
    merge_id = _correct(stack, people, "member", "501").json()["merge_id"]
    _set_units(app, connection_id, 510)
    shown = _resolve(stack, people, merge_id, "approve")
    assert shown.status_code == 409 and shown.json()["error"]["live_value"] == "510"

    _set_units(app, connection_id, 520)          # moves again after the owner looked
    again = _resolve(stack, people, merge_id, "apply_anyway", live_value="510")
    assert again.status_code == 409, again.text
    assert again.json()["error"]["code"] == "stale"
    assert again.json()["error"]["live_value"] == "520"
    assert _units(app, connection_id) == 520


# ============================================================== repair =====
# §7.5 and §14.1 "Repair (v6.1)": the record commits first, the hosted
# database after it. Stopping in between leaves a change the hosted database
# lacks, and the repair -- run at every startup, before traffic -- applies it,
# but only onto the recorded before value.

def _latest_edit(app, connection_id: int):
    with app.state.sessions() as session:
        return session.execute(text(
            "SELECT id, before_value, after_value FROM edit_log "
            "WHERE connection_id = :c ORDER BY id DESC LIMIT 1"
        ), {"c": connection_id}).one()


def _stopped_owner_correction(stack, people, monkeypatch, value: str) -> None:
    """An owner's correction whose process stops after the record commits
    and before the hosted commit."""
    from api import routes_merges  # noqa: PLC0415

    def stop() -> None:
        raise RuntimeError("stopped between the two commits")

    monkeypatch.setattr(routes_merges, "_between_commits", stop)
    with pytest.raises(RuntimeError, match="stopped between"):
        _correct(stack, people, "owner", value)
    monkeypatch.undo()


def test_a_write_stopped_between_its_two_commits_is_repaired(stack, people, monkeypatch):
    from app.main import app  # noqa: PLC0415
    from core import repair  # noqa: PLC0415

    connection_id = people["ids"]["connection"]
    _set_units(app, connection_id, 600)
    _stopped_owner_correction(stack, people, monkeypatch, "610")

    assert _units(app, connection_id) == 600, "the hosted database kept an unrecorded change"
    edit = _latest_edit(app, connection_id)
    assert (edit.before_value, edit.after_value) == ("600", "610"), "the decision was not recorded"

    report = repair.run(app.state.sessions, app.state.engines)
    assert edit.id in report.applied
    assert _units(app, connection_id) == 610
    again = repair.run(app.state.sessions, app.state.engines)
    assert edit.id not in again.applied and _units(app, connection_id) == 610


def test_repair_flags_a_cell_holding_neither_value_and_changes_nothing(
        stack, people, monkeypatch):
    from app.main import app  # noqa: PLC0415
    from core import repair  # noqa: PLC0415

    connection_id = people["ids"]["connection"]
    _set_units(app, connection_id, 600)
    _stopped_owner_correction(stack, people, monkeypatch, "630")
    _set_units(app, connection_id, 640)      # changed outside the record

    edit = _latest_edit(app, connection_id)
    report = repair.run(app.state.sessions, app.state.engines)
    assert edit.id in report.flagged
    assert _units(app, connection_id) == 640, "repair overwrote a value it did not record"
    with app.state.sessions() as session:
        flagged = session.execute(text(
            "SELECT count(*) FROM audit_log WHERE action = 'repair.conflict' AND target = :t"
        ), {"t": f"edit:{edit.id}"}).scalar_one()
    assert flagged == 1, "flagged once for the owner, not once per startup"
    repair.run(app.state.sessions, app.state.engines)


def test_repair_rebuilds_an_open_requests_missing_overlay_row(stack, people):
    from app.main import app  # noqa: PLC0415
    from core import repair  # noqa: PLC0415
    from db.edits_engine import overlay_table_for  # noqa: PLC0415

    connection_id = people["ids"]["connection"]
    _set_units(app, connection_id, 700)
    _correct(stack, people, "member", "701")
    table = overlay_table_for(people["ids"]["member"], "shipments")
    engine = app.state.engines.tenants.edits(_connection(app, connection_id))
    with engine.begin() as conn:
        conn.execute(text(f"DELETE FROM {table}"))

    repair.run(app.state.sessions, app.state.engines)
    with engine.connect() as conn:
        cells = [tuple(r) for r in conn.execute(text(
            f"SELECT pk_value, column_name, after_value FROM {table}"))]
    assert (str(SHIPMENT), "units", "701") in cells
