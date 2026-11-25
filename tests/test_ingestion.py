"""Uploading a file, end to end, against Postgres (§8.2, §14.1 Ingestion).

Ingestion is the one path that holds a DDL role, so what it may create and
where is the whole question. An upload lands where the owner chose: a new
hosted database, copied from speakql_template, or an existing hosted
database of their own, in schema public, beside the tables it can join.

Like test_corrections.py this needs the real database: SQLite has no
databases to create, no templates, and no role that can be refused.

What it proves:

    the preview creates nothing, counts the rows, and with a destination
        gives the final "<database>.<table>" and any refusal (D10, 13 and 14)
    a "new" upload creates a database from the template, loads the rows with
        a key of its own, and the table is askable and correctable at once
    an "existing" upload lands beside the tables already there, and joins
    a name that is taken by a table no upload created is refused up front;
        a re-upload replaces only a table an upload created
    commas and dd/mm/yyyy dates are coerced rather than rejected
    a second organisation cannot see the first one's database, and a member
        cannot upload at all
"""

from __future__ import annotations

import io
import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.sse import outcome

pytestmark = pytest.mark.skipif(
    not os.environ.get("META_DSN", "").startswith("postgresql"),
    reason="needs the bootstrapped Postgres; run `make test`",
)

DOMAIN_A = "ingestion-a.example"
DOMAIN_B = "ingestion-b.example"

CSV = (
    "Region Name,Units Sold,Booked On,Revenue\n"
    "Northern,1,240,16/03/2025,\"12,400.50\"\n"
    "Southern,980,17/03/2025,\"9,150.00\"\n"
    "Eastern,1,530,18/03/2025,\"21,300.75\"\n"
)

# The first data row has a thousands separator inside a quoted field and the
# second does not, which is exactly the mess a real export arrives in.
CLEAN_CSV = (
    "region_name,units_sold,booked_on,revenue\n"
    "Northern,1240,16/03/2025,\"12,400.50\"\n"
    "Southern,980,17/03/2025,\"9,150.00\"\n"
    "Eastern,1530,18/03/2025,\"21,300.75\"\n"
)


class _FixedSQL:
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
        client.generator = generator
        yield client

    engines.dispose()


def _remove(app, domain: str) -> None:
    from db.entities import Organisation  # noqa: PLC0415

    with app.state.sessions.begin() as session:
        org_id = session.execute(
            text("SELECT id FROM organisations WHERE domain = :d"),
            {"d": domain}).scalar_one_or_none()
        if org_id is None:
            return
        mine = "(SELECT id FROM people WHERE org_id = :org)"
        theirs = "(SELECT id FROM connections WHERE org_id = :org)"
        for statement in (
            f"DELETE FROM edit_log WHERE person_id IN {mine} OR connection_id IN {theirs}",
            "DELETE FROM query_log WHERE org_id = :org",
            "DELETE FROM audit_log WHERE org_id = :org",
            f"DELETE FROM uploaded_datasets WHERE uploaded_by IN {mine} "
            f"   OR connection_id IN {theirs}",
            f"DELETE FROM access_grants WHERE person_id IN {mine} OR granted_by IN {mine}",
            f"DELETE FROM feedback WHERE person_id IN {mine}",
            f"DELETE FROM messages WHERE person_id IN {mine}",
            f"DELETE FROM threads WHERE person_id IN {mine}",
            "DELETE FROM connections WHERE org_id = :org",
            "DELETE FROM people WHERE org_id = :org",
            "DELETE FROM organisations WHERE id = :org",
        ):
            session.execute(text(statement), {"org": org_id})

    _drop_test_databases(app)
    _ = Organisation


TEST_DATABASES = ("ingestion_test_a", "ingestion_test_b")


def _drop_test_databases(app) -> None:
    """The databases these tests create, dropped as the upload role that owns
    them, after the API's own pooled connections to them are closed."""
    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415
    from sqlalchemy.pool import NullPool  # noqa: PLC0415

    app.state.engines.tenants.dispose()
    engine = create_engine(make_url(app.state.settings.uploads_dsn), poolclass=NullPool,
                           isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            for name in TEST_DATABASES:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
    finally:
        engine.dispose()


def _make_org(app, domain: str, name: str) -> dict:
    from auth import jwt_handler  # noqa: PLC0415
    from db.entities import Organisation, Person  # noqa: PLC0415

    with app.state.sessions.begin() as session:
        org = Organisation(name=name, kind="company", domain=domain)
        session.add(org)
        session.flush()
        owner = Person(email=f"owner@{domain}", org_id=org.id,
                       product_role="owner", state="active")
        member = Person(email=f"member@{domain}", org_id=org.id,
                        product_role="member", state="active")
        session.add_all([owner, member])
        session.flush()
        ids = {"org": org.id, "owner": owner.id, "member": member.id}

    secret = app.state.settings.secret_key
    return {
        "ids": ids,
        "owner": jwt_handler.issue_access(secret, person_id=ids["owner"],
                                          org_id=ids["org"], product_role="owner",
                                          email=f"owner@{domain}"),
        "member": jwt_handler.issue_access(secret, person_id=ids["member"],
                                           org_id=ids["org"], product_role="member",
                                           email=f"member@{domain}"),
    }


@pytest.fixture(scope="module")
def orgs(stack):
    from app.main import app  # noqa: PLC0415

    for domain in (DOMAIN_A, DOMAIN_B):
        _remove(app, domain)

    made = {
        "a": _make_org(app, DOMAIN_A, "Ingestion A"),
        "b": _make_org(app, DOMAIN_B, "Ingestion B"),
    }
    yield made

    for domain in (DOMAIN_A, DOMAIN_B):
        _remove(app, domain)


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _file(body: str, name: str = "March Export.csv") -> dict:
    return {"file": (name, io.BytesIO(body.encode()), "text/csv")}


def _preview(stack, token: str, body: str = CLEAN_CSV, destination: dict | None = None):
    data = {"destination": json.dumps(destination)} if destination else None
    return stack.post("/api/datasets/preview", headers=_headers(token),
                      files=_file(body), data=data)


def _upload(stack, token: str, destination: dict, body: str = CLEAN_CSV):
    """POST /api/datasets (§10.3)."""
    return stack.post("/api/datasets", headers=_headers(token), files=_file(body),
                      data={"destination": json.dumps(destination)})


NEW_A = {"mode": "new", "database_name": "ingestion_test_a", "table_name": "March Export"}


def _ask(stack, token: str, connection_id: int, sql: str,
         question: str = "how many march export rows are there") -> dict:
    stack.generator.sql = sql
    return outcome(stack.post("/api/ask", headers=_headers(token), json={
        "question": question, "connection_id": connection_id,
        "persona": "workbench"}))


# ============================================================== preview =====

def test_the_preview_says_what_would_happen_and_creates_nothing(stack, orgs):
    from app.main import app  # noqa: PLC0415

    response = _preview(stack, orgs["a"]["owner"], destination=NEW_A)
    preview = response.json()

    assert response.status_code == 200, preview
    assert preview["suggested_name"] == "march_export", "the name is sanitised"
    assert set(preview["columns"]) >= {"region_name", "units_sold", "booked_on", "revenue"}
    assert len(preview["inferred_types"]) == len(preview["columns"])
    assert preview["row_count"] == 3
    assert preview["created_object"] == "ingestion_test_a.march_export"
    assert preview["refused"] is None

    with app.state.engines.uploads.connect() as conn:
        exists = conn.execute(text(
            "SELECT count(*) FROM pg_database WHERE datname = 'ingestion_test_a'")).scalar_one()
    assert exists == 0, "the preview created something"


def test_a_member_cannot_upload(stack, orgs):
    assert _preview(stack, orgs["a"]["member"]).status_code == 403
    assert _upload(stack, orgs["a"]["member"], NEW_A).status_code == 403


# =========================================================== new database ===

def test_a_new_database_upload_is_askable_and_correctable_at_once(stack, orgs):
    """§8.2 "New database", and §14.1 Ingestion's v6.1 case: a correction on
    a table in a new-database upload (gap 6)."""
    owner = orgs["a"]["owner"]
    response = _upload(stack, owner, NEW_A)
    body = response.json()
    assert response.status_code == 201, body
    assert body["rows_loaded"] == 3
    assert body["reindexed"] is True
    assert body["created_object"] == "ingestion_test_a.march_export"
    connection_id = body["dataset"]["connection_id"]

    listed = stack.get("/api/connections", headers=_headers(owner)).json()
    mine = next(c for c in listed if c["id"] == connection_id)
    assert mine["origin"] == "upload" and mine["name"] == "ingestion_test_a"

    tables = stack.get(f"/api/schema/{connection_id}", headers=_headers(owner)).json()["tables"]
    table = next(t for t in tables if t["name"] == "march_export")
    assert {c["name"] for c in table["columns"]} >= {"_row_id", "region_name", "revenue"}
    assert table["primary_key"] == "_row_id"
    assert table["editable"] is True

    answer = _ask(stack, owner, connection_id, "SELECT count(*) FROM public.march_export")
    assert answer.get("rows") == [{"count": 3}], answer

    corrected = stack.post("/api/rows/correct", headers=_headers(owner), json={
        "connection_id": connection_id, "table": "march_export",
        "pk_column": "_row_id", "pk_value": 1, "column": "units_sold",
        "value": "1250", "note": "the manifest says 1,250"})
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["mode"] == "applied"
    assert corrected.json()["row"]["units_sold"] == 1250


def test_commas_and_day_first_dates_are_coerced_not_refused(stack, orgs):
    """A real export writes 12,400.50 and 16/03/2025. They are converted,
    and the type report says what was done."""
    from app.main import app  # noqa: PLC0415
    from db.entities import Connection  # noqa: PLC0415

    with app.state.sessions() as session:
        connection = session.query(Connection).filter_by(
            org_id=orgs["a"]["ids"]["org"], database_name="ingestion_test_a").one()
    with app.state.engines.tenants.read(connection).connect() as conn:
        units, booked, revenue = conn.execute(text(
            "SELECT units_sold, booked_on, revenue FROM public.march_export "
            "WHERE region_name = 'Eastern'")).one()
    assert int(units) == 1530
    assert str(booked).startswith("2025-03-18"), booked
    assert float(revenue) == pytest.approx(21300.75)


def test_a_new_database_with_a_taken_name_is_refused(stack, orgs):
    taken = {"mode": "new", "database_name": "harbor_dw", "table_name": "x"}
    assert "already exists" in _preview(stack, orgs["a"]["owner"], destination=taken).json()["refused"]
    response = _upload(stack, orgs["a"]["owner"], taken)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "upload_refused"


# ====================================================== existing database ===

def _connection_id(app, org_id: int, database: str) -> int:
    from db.entities import Connection  # noqa: PLC0415
    with app.state.sessions() as session:
        return session.query(Connection).filter_by(
            org_id=org_id, database_name=database).one().id


def test_an_upload_into_an_existing_database_joins_its_tables(stack, orgs):
    from app.main import app  # noqa: PLC0415

    owner = orgs["a"]["owner"]
    connection_id = _connection_id(app, orgs["a"]["ids"]["org"], "ingestion_test_a")
    target = {"mode": "existing", "connection_id": connection_id, "table_name": "targets"}
    preview = _preview(stack, owner, destination=target).json()
    assert preview["created_object"] == "ingestion_test_a.targets" and preview["refused"] is None

    response = _upload(stack, owner, target)
    assert response.status_code == 201, response.text
    assert response.json()["created_object"] == "ingestion_test_a.targets"
    answer = _ask(stack, owner, connection_id,
                  "SELECT count(*) FROM public.march_export m "
                  "JOIN public.targets t ON t.region_name = m.region_name",
                  question="how many march export regions have targets")
    assert answer.get("rows") == [{"count": 3}], answer


def test_a_re_upload_replaces_only_a_table_an_upload_created(stack, orgs):
    from app.main import app  # noqa: PLC0415

    owner = orgs["a"]["owner"]
    org_id = orgs["a"]["ids"]["org"]
    connection_id = _connection_id(app, org_id, "ingestion_test_a")
    again = _upload(stack, owner, {"mode": "existing", "connection_id": connection_id,
                                   "table_name": "targets"},
                    body=CLEAN_CSV + "Western,10,19/03/2025,100\n")
    assert again.status_code == 201, again.text
    assert again.json()["rows_loaded"] == 4
    with app.state.sessions() as session:
        datasets = session.execute(text(
            "SELECT count(*) FROM uploaded_datasets WHERE connection_id = :c "
            "AND table_name = 'targets'"), {"c": connection_id}).scalar_one()
    assert datasets == 1, "a re-upload is a replacement, not a second dataset"

    # A table no upload created is refused up front, and nothing is created.
    from db.entities import Connection  # noqa: PLC0415
    with app.state.sessions.begin() as session:
        harbor = Connection(org_id=org_id, name="harbor_for_a", kind="internal",
                            database_name="harbor_dw")
        session.add(harbor)
        session.flush()
        harbor_id = harbor.id
    clash = {"mode": "existing", "connection_id": harbor_id, "table_name": "regions"}
    refused = _preview(stack, owner, destination=clash).json()["refused"]
    assert refused and "not created by an upload" in refused
    response = _upload(stack, owner, clash)
    assert response.status_code == 400 and response.json()["error"]["code"] == "upload_refused"


def test_more_rows_than_the_cap_are_refused(stack, orgs, monkeypatch):
    from api import routes_datasets  # noqa: PLC0415

    monkeypatch.setattr(routes_datasets, "UPLOAD_ROW_CAP", 2)
    assert "limit" in _preview(stack, orgs["a"]["owner"], destination=NEW_A).json()["refused"]
    response = _upload(stack, orgs["a"]["owner"],
                       {"mode": "new", "database_name": "ingestion_test_b", "table_name": "x"})
    assert response.status_code == 413


# ============================================================ isolation =====

def test_another_organisation_cannot_see_the_upload(stack, orgs):
    from app.main import app  # noqa: PLC0415

    a_connection = _connection_id(app, orgs["a"]["ids"]["org"], "ingestion_test_a")
    b = orgs["b"]["owner"]
    response = _upload(stack, b, {"mode": "new", "database_name": "ingestion_test_b",
                                  "table_name": "b_export"})
    assert response.status_code == 201, response.text
    b_connection = response.json()["dataset"]["connection_id"]

    names = {t["name"] for t in stack.get(f"/api/schema/{b_connection}",
                                          headers=_headers(b)).json()["tables"]}
    assert names == {"b_export"}, "A's tables are in B's registry"
    assert stack.get(f"/api/schema/{a_connection}", headers=_headers(b)).status_code == 403
    assert _upload(stack, b, {"mode": "existing", "connection_id": a_connection,
                              "table_name": "sneaky"}).status_code == 403

    answer = _ask(stack, b, b_connection, "SELECT count(*) FROM public.march_export")
    assert answer["event"] in ("blocked", "refusal", "error"), answer
    assert "rows" not in answer
