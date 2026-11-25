"""End-to-end tests through the real app (§10, §14.1).

These drive the actual FastAPI application with a real database behind it --
SQLite, because these tests are about *authorisation and shape*, not about
Postgres roles. The privilege assertions in test_privileges.py cover what only
Postgres can answer, and they need the container.

What is proved here is the part that no grant can save you from: that the
application itself refuses the right requests, in the §10.7 envelope, and
answers in the §10 shapes.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from tests.sse import outcome

os.environ.setdefault("SECRET_KEY", "test-only-key")
os.environ.setdefault("ENCRYPTION_KEY", "test-only-encryption-key")
for var in ("META_DSN", "RO_DSN", "WRITE_DSN", "EDITS_DSN", "UPLOADS_DSN"):
    os.environ.setdefault(var, "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SPEAKQL_ENV", "test")


class _OneTenant:
    """Stand-in for db.tenant_engine.TenantEngines: every connection resolves
    to the one SQLite database. That each connection really gets its OWN
    engine is asserted in tests/test_isolation.py, without a server; here the
    point is only that routes go through `tenants` at all."""

    def __init__(self, engine):
        self._engine = engine

    def read(self, connection):
        return self._engine

    def write(self, connection):
        from db.tenant_engine import WriteNotSupported  # noqa: PLC0415
        if connection.kind != "internal":
            raise WriteNotSupported("internal warehouses only")
        return self._engine

    edits = write

    def expected_database(self, connection):
        return None  # SQLite has no current_database(); see test_isolation.py

    def forget(self, connection_id):
        pass

    def dispose(self):
        pass


class _OneEngine:
    """Stand-in for db.engines.Engines. Role separation is enforced by
    Postgres and is asserted in tests/test_privileges.py."""

    def __init__(self, engine):
        self.meta = self.uploads = engine
        self.tenants = _OneTenant(engine)

    def check(self) -> dict[str, str]:
        return {k: "ok" for k in ("meta", "read", "write", "edits", "uploads")}

    def dispose(self) -> None:
        self.meta.dispose()


class _Stub:
    """A generator that writes whatever the test sets. Named like Model B,
    so its answers are local ones."""

    name = "codet5-small"

    def __init__(self) -> None:
        self.sql = ""
        self.confidence = 0.99

    def generate(self, question, schema):
        from core.sql_generator import Candidate  # noqa: PLC0415
        return Candidate(self.sql, self.confidence, self.name)


def _limiter(**overrides):
    from app.ratelimit import RateLimiter  # noqa: PLC0415
    # Every test signs in from the same TestClient address, so the
    # per-network cap is raised here; the tests that are ABOUT the caps
    # install their own limiter.
    limits = dict(ask_per_hour=100, upload_per_org_hour=10, export_per_hour=10,
                  codes_per_ip_hour=10_000)
    limits.update(overrides)
    return RateLimiter(**limits)


@pytest.fixture(scope="module")
def client():
    from sqlalchemy.pool import StaticPool  # noqa: PLC0415

    from app.main import app            # noqa: PLC0415 - after env is set
    from app.mailer import Mailer       # noqa: PLC0415
    from db.entities import Base        # noqa: PLC0415
    from db.session import SessionFactory  # noqa: PLC0415

    # StaticPool keeps ONE connection, so the in-memory database survives
    # across TestClient's worker thread. Without it every request gets a fresh
    # empty database and nothing persists.
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    # The "warehouse" the asking tests read: a database attached to the same
    # connection under the name `public`, so the correction path's
    # "public"."orders" resolves, and so does a bare `orders`. One amount is
    # missing, which is what an incomplete answer counts.
    with engine.begin() as conn:
        conn.execute(text("ATTACH DATABASE ':memory:' AS public"))
        conn.execute(text("CREATE TABLE public.orders (order_id INTEGER PRIMARY KEY, "
                          "region TEXT NOT NULL, amount NUMERIC NULL)"))
        conn.execute(text("INSERT INTO public.orders VALUES (1, 'North', 100), "
                          "(2, 'North', 50), (3, 'South', 70), (4, 'South', NULL)"))

    with TestClient(app) as test_client:
        # Replace the Postgres-backed state with the in-memory one. The app
        # reaches everything through app.state, which is exactly what makes
        # this swap possible without touching a single route.
        app.state.sessions = SessionFactory(engine)
        app.state.engines = _OneEngine(engine)
        app.state.mailer = Mailer(env="test")
        app.state.limiter = _limiter()
        app.state.llm = None
        app.state.llm_client = None
        app.state.generator = None
        app.state.retriever = None
        yield test_client

    engine.dispose()


def _app():
    from app.main import app  # noqa: PLC0415
    return app


def _code_for(email: str) -> str:
    """Read the code out of the development mailer's outbox."""
    for message in reversed(_app().state.mailer.outbox):
        if message.to == email and "code is" in message.body:
            return "".join(c for c in message.body if c.isdigit())[:6]
    raise AssertionError(f"no code was sent to {email}")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def sign_up(client, email: str, *, role_choice: str | None = "setting_up",
            invite_token: str | None = None) -> dict:
    body = {"email": email}
    if invite_token:
        body["invite_token"] = invite_token
    started = client.post("/api/auth/signup", json=body)
    assert started.status_code == 200, started.text
    verify = {"email": email, "code": _code_for(email)}
    if started.json().get("first_user"):
        verify["role_choice"] = role_choice
    verified = client.post("/api/auth/verify", json=verify)
    assert verified.status_code == 200, verified.text
    return verified.json()


def sign_in(client, email: str, **kwargs) -> str:
    return sign_up(client, email, **kwargs)["access_token"]


def _let_a_minute_pass(email: str) -> None:
    """The resend cooldown is per address and in memory; clear only it."""
    from app.ratelimit import Limited  # noqa: PLC0415
    limiter = _app().state.limiter
    with limiter._lock:
        limiter._buckets.pop((email, Limited.CODE_RESEND), None)


# ============================================================== health ======

def test_health_has_the_contract_shape(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"status", "models_ready", "fallback_reachable", "version"}
    assert set(body["models_ready"]) == {"generator", "retriever"}
    assert body["status"] == "ok"
    assert body["fallback_reachable"] is False


def test_the_old_paths_are_gone(client):
    """§10: outside /api/ there is only /docs and /openapi.json."""
    for path in ("/health", "/", "/redoc", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404, path
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


# ============================================================== errors ======

def test_a_malformed_request_is_400_in_the_envelope(client):
    response = client.post("/api/auth/signup", json={"email": "not-an-address"})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert error["message"].startswith("email")


def test_an_unknown_path_uses_the_envelope_too(client):
    response = client.get("/api/nowhere")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not Found"}}


# =============================================================== signup ======

def test_a_work_address_is_the_first_user_of_its_domain(client):
    response = client.post("/api/auth/signup", json={"email": "priya@trellisfoods.io"})
    assert response.status_code == 200
    assert response.json() == {"first_user": True, "domain": "trellisfoods.io"}


def test_a_gmail_address_gets_a_personal_workspace(client):
    response = client.post("/api/auth/signup", json={"email": "someone@gmail.com"})
    assert response.json() == {"first_user": False, "personal": True}


def test_two_gmail_users_are_two_separate_tenants(client):
    """The isolation guarantee, end to end.

    If this ever fails, every Gmail user in the world is in one organisation
    reading each other's warehouses. It is the worst failure this system can
    have.
    """
    token_a = sign_in(client, "alice@gmail.com")
    token_b = sign_in(client, "bob@gmail.com")

    org_a = client.get("/api/org", headers=_auth(token_a)).json()
    org_b = client.get("/api/org", headers=_auth(token_b)).json()

    assert org_a["organisation"]["id"] != org_b["organisation"]["id"], \
        "two Gmail users landed in ONE organisation"
    assert org_a["organisation"]["kind"] == org_b["organisation"]["kind"] == "personal"
    assert org_a["organisation"]["domain"] is None
    assert org_a["people_count"] == org_b["people_count"] == 1


def test_the_first_user_says_setting_up_before_the_code_is_spent(client):
    email = "founder@firstco.io"
    client.post("/api/auth/signup", json={"email": email})
    code = _code_for(email)

    unanswered = client.post("/api/auth/verify", json={"email": email, "code": code})
    assert unanswered.status_code == 400
    assert unanswered.json()["error"]["code"] == "role_choice_required"

    # The question cost nothing: the same code still works.
    owner = client.post("/api/auth/verify",
                        json={"email": email, "code": code, "role_choice": "setting_up"})
    assert owner.status_code == 200, owner.text
    body = owner.json()
    assert set(body) == {"access_token", "refresh_token", "person", "organisation"}
    assert body["person"]["product_role"] == "owner"
    assert body["organisation"] == {"id": body["organisation"]["id"],
                                    "name": "Firstco", "kind": "company",
                                    "domain": "firstco.io"}


def test_joining_a_domain_nobody_registered_is_a_dead_end(client):
    email = "lost@nobody-here.io"
    client.post("/api/auth/signup", json={"email": email})
    response = client.post("/api/auth/verify", json={
        "email": email, "code": _code_for(email), "role_choice": "joining"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "nothing_to_join"


def test_a_second_person_from_a_registered_domain_joins_pending(client):
    sign_in(client, "boss@joinme.io")
    started = client.post("/api/auth/signup", json={"email": "newbie@joinme.io"})
    assert started.json() == {"first_user": False, "domain": "joinme.io",
                              "organisation": "Joinme"}
    session = client.post("/api/auth/verify", json={
        "email": "newbie@joinme.io", "code": _code_for("newbie@joinme.io")}).json()
    assert session["person"]["product_role"] == "member"
    assert session["person"]["state"] == "pending"

    # Waiting for approval: they can see that, and nothing else.
    me = client.get("/api/auth/me", headers=_auth(session["access_token"]))
    assert me.status_code == 200
    assert me.json()["person"]["state"] == "pending"
    assert client.get("/api/connections",
                      headers=_auth(session["access_token"])).status_code == 403


def test_signing_up_again_points_to_sign_in(client):
    sign_in(client, "again@gmail.com")
    response = client.post("/api/auth/signup", json={"email": "again@gmail.com"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "already_registered"


def test_a_wrong_code_is_refused_and_counted(client):
    client.post("/api/auth/signup", json={"email": "wrong@gmail.com"})
    response = client.post("/api/auth/verify",
                           json={"email": "wrong@gmail.com", "code": "000000"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "wrong_code"
    assert "attempts left" in response.json()["error"]["message"]


def test_a_code_cannot_be_used_twice(client):
    email = "once@gmail.com"
    client.post("/api/auth/signup", json={"email": email})
    code = _code_for(email)
    assert client.post("/api/auth/verify",
                       json={"email": email, "code": code}).status_code == 200
    second = client.post("/api/auth/verify", json={"email": email, "code": code})
    assert second.status_code == 400
    assert second.json()["error"]["code"] == "no_code"


def test_a_code_is_kept_only_as_a_hash_and_survives_a_restart(client):
    """§3.5 and §11.1: codes live in otp_codes, hashed. Nothing about a code
    is held in the API process, so a restart -- new sessions, new limiter,
    new mailer -- does not lose one somebody is about to type."""
    from app.mailer import Mailer  # noqa: PLC0415
    from db.entities import OtpCode  # noqa: PLC0415
    from db.session import SessionFactory  # noqa: PLC0415

    app = _app()
    email = "restart@gmail.com"
    client.post("/api/auth/signup", json={"email": email})
    code = _code_for(email)

    with app.state.sessions() as session:
        row = session.scalar(select(OtpCode).where(OtpCode.email == email))
        assert row.purpose == "signup"
        assert code not in (row.code_hash, str(row.id))
        assert len(row.code_hash) == 64

    saved = (app.state.sessions, app.state.limiter, app.state.mailer)
    app.state.sessions = SessionFactory(app.state.engines.meta)
    app.state.limiter = _limiter()
    app.state.mailer = Mailer(env="test")
    try:
        verified = client.post("/api/auth/verify", json={"email": email, "code": code})
        assert verified.status_code == 200, verified.text
    finally:
        app.state.sessions, app.state.limiter, app.state.mailer = saved


# ================================================================ login ======

def test_signing_in_takes_a_five_minute_code(client):
    sign_in(client, "returning@gmail.com")
    _let_a_minute_pass("returning@gmail.com")

    started = client.post("/api/auth/login/request-otp",
                          json={"email": "returning@gmail.com"})
    assert started.status_code == 200
    assert started.json() == {"sent": True, "ttl_seconds": 300, "resend_after": 60}
    mail = _app().state.mailer.outbox[-1]
    assert mail.subject == "Your SpeakQL sign-in code"
    assert "five minutes" in mail.body

    session = client.post("/api/auth/login/verify", json={
        "email": "returning@gmail.com", "code": _code_for("returning@gmail.com")})
    assert session.status_code == 200, session.text
    assert session.json()["person"]["email"] == "returning@gmail.com"


def test_requesting_a_code_does_not_reveal_who_has_an_account(client):
    outbox = _app().state.mailer.outbox
    before = len(outbox)
    response = client.post("/api/auth/login/request-otp",
                           json={"email": "stranger@gmail.com"})
    assert response.status_code == 200
    assert response.json() == {"sent": True, "ttl_seconds": 300, "resend_after": 60}
    assert len(outbox) == before, "a code was mailed to an address with no account"


def test_a_new_login_code_cancels_the_old_one(client):
    email = "cancel@gmail.com"
    sign_in(client, email)
    _let_a_minute_pass(email)
    client.post("/api/auth/login/request-otp", json={"email": email})
    first = _code_for(email)
    _let_a_minute_pass(email)
    client.post("/api/auth/login/request-otp", json={"email": email})
    second = _code_for(email)
    if first == second:
        pytest.skip("the two random codes happened to match")

    assert client.post("/api/auth/login/verify",
                       json={"email": email, "code": first}).status_code == 400
    assert client.post("/api/auth/login/verify",
                       json={"email": email, "code": second}).status_code == 200


def test_refresh_returns_only_an_access_token(client):
    session = sign_up(client, "refresh@gmail.com")
    response = client.post("/api/auth/refresh",
                           json={"refresh_token": session["refresh_token"]})
    assert response.status_code == 200
    assert set(response.json()) == {"access_token"}
    assert client.get("/api/auth/me",
                      headers=_auth(response.json()["access_token"])).status_code == 200


def test_tokens_last_fifteen_minutes_and_seven_days(client):
    import jwt  # noqa: PLC0415
    session = sign_up(client, "lifetimes@gmail.com")
    access = jwt.decode(session["access_token"], options={"verify_signature": False})
    refresh = jwt.decode(session["refresh_token"], options={"verify_signature": False})
    assert access["exp"] - access["iat"] == 15 * 60
    assert refresh["exp"] - refresh["iat"] == 7 * 24 * 3600


def test_logout_is_204(client):
    token = sign_in(client, "leaving@gmail.com")
    assert client.post("/api/auth/logout", headers=_auth(token)).status_code == 204


def test_me_has_the_contract_shape(client):
    token = sign_in(client, "whoami@gmail.com")
    body = client.get("/api/auth/me", headers=_auth(token)).json()
    assert set(body) == {"person", "organisation", "grants", "persona"}
    assert body["person"]["email"] == "whoami@gmail.com"
    assert body["person"]["product_role"] == "owner"
    assert body["organisation"]["kind"] == "personal"
    assert body["persona"] == "workbench"


# ======================================================= authorisation ======

def test_no_token_is_401(client):
    response = client.get("/api/org")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_a_garbage_token_is_401(client):
    assert client.get("/api/org", headers=_auth("not.a.token")).status_code == 401


def test_a_refresh_token_is_not_an_access_token(client):
    """A refresh token lives a week. Accepting one as an access token would
    silently extend every session to a week."""
    session = sign_up(client, "kinds@gmail.com")
    assert client.get("/api/org",
                      headers=_auth(session["refresh_token"])).status_code == 401


def test_another_tenants_connection_is_refused_and_audited(client):
    """Refused with the same message a non-existent one gets, so existence
    cannot be discovered by iterating -- and the attempt is recorded."""
    from db.entities import AuditLog  # noqa: PLC0415

    token = sign_in(client, "solo@gmail.com")
    missing = client.get("/api/schema/999999", headers=_auth(token))
    assert missing.status_code == 403
    assert "not yours" in missing.json()["error"]["message"]

    with _app().state.sessions() as session:
        rows = session.scalars(select(AuditLog).where(
            AuditLog.target == "connection:999999")).all()
    assert len(rows) == 1
    assert rows[0].action == "security.object_denied"


def test_a_personal_workspace_owner_sees_only_their_own(client):
    token = sign_in(client, "alone@gmail.com")
    people = client.get("/api/org/people", headers=_auth(token))
    assert people.status_code == 200
    assert len(people.json()) == 1
    assert set(people.json()[0]) == {"person", "product_role", "state", "grants"}
    assert client.get("/api/connections", headers=_auth(token)).json() == []


# ============================================================== asking ======

@pytest.fixture(scope="module")
def asker(client):
    """An owner with one hosted database holding `orders`, and a stub Model B."""
    from db.entities import Connection, EditableTable, SchemaColumn  # noqa: PLC0415

    app = _app()
    token = sign_in(client, "asker@gmail.com")
    org_id = client.get("/api/org", headers=_auth(token)).json()["organisation"]["id"]
    with app.state.sessions.begin() as session:
        connection = Connection(org_id=org_id, name="sales", kind="internal",
                                database_name="sales_dw")
        session.add(connection)
        session.flush()
        for name, kind in (("order_id", "integer"), ("region", "text"),
                           ("amount", "numeric")):
            session.add(SchemaColumn(
                connection_id=connection.id, schema_name="public",
                table_name="orders", column_name=name, data_type=kind,
                description=f"{name} of an order", is_public=True))
        session.add(EditableTable(connection_id=connection.id, schema_name="public",
                                  table_name="orders", pk_column="order_id"))
        connection_id = connection.id

    stub = _Stub()
    app.state.generator = stub
    yield {"token": token, "connection_id": connection_id, "stub": stub}
    app.state.generator = None


def _ask(client, asker, question: str, sql: str = "", **extra):
    asker["stub"].sql = sql
    body = {"question": question, "connection_id": asker["connection_id"],
            "persona": "workbench", **extra}
    return client.post("/api/ask", headers=_auth(asker["token"]), json=body)


TOTALS = "SELECT region, SUM(amount) AS total FROM orders GROUP BY region ORDER BY region"


def test_with_no_generator_at_all_asking_is_503(client):
    from db.entities import Connection, QueryLog  # noqa: PLC0415

    token = sign_in(client, "nogenerator@gmail.com")
    org_id = client.get("/api/org", headers=_auth(token)).json()["organisation"]["id"]
    with _app().state.sessions.begin() as session:
        connection = Connection(org_id=org_id, name="wh", kind="internal",
                                database_name="wh")
        session.add(connection)
        session.flush()
        connection_id = connection.id

    response = client.post("/api/ask", headers=_auth(token), json={
        "question": "total amount of orders", "connection_id": connection_id,
        "persona": "workbench"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "fallback_unavailable"
    with _app().state.sessions() as session:
        logged = session.scalars(select(QueryLog).where(
            QueryLog.connection_id == connection_id)).all()
    assert [row.route for row in logged] == ["none"]


def test_an_answer_streams_twelve_stages_one_outcome_then_done(client, asker):
    answer = outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    assert answer["event"] == "answer"
    assert answer["stages"] == list(range(1, 13))
    assert answer["rows"] == [{"region": "North", "total": 150},
                              {"region": "South", "total": 70}]
    assert answer["headline"] == "2 rows"
    assert set(answer["seal"]) == {"route", "confidence", "escalated", "latency_ms",
                                   "row_count", "used_pending", "truncated"}
    assert answer["seal"]["route"] == "local"
    assert answer["seal"]["confidence"] == 0.99
    assert answer["seal"]["escalated"] is False
    assert answer["seal"]["row_count"] == 2
    assert answer["chart"]["chart"] in ("bar", "table")
    assert answer["explanation"]
    assert set(answer["done"]) == {"message_id", "latency_ms", "thread_id"}
    assert answer["done"]["latency_ms"] == answer["seal"]["latency_ms"]


def test_one_number_is_the_headline_and_missing_values_are_counted(client, asker):
    """§4.4 "Incomplete": the order with no amount is left out of the total,
    and the answer says so rather than quietly coming up short."""
    answer = outcome(_ask(client, asker, "total amount of orders",
                          "SELECT SUM(amount) AS total FROM orders"))
    assert answer["headline"] == "220"
    # D10, gap 1: the excluded rows themselves, key included, so the missing
    # cell can be marked and filled.
    assert answer["incomplete"] == {
        "excluded_rows": 1, "column": "orders.amount", "table": "orders",
        "pk_column": "order_id",
        "rows": [{"order_id": 4, "region": "South", "amount": None}],
        "pending_cells": [],
    }
    assert answer["pending_cells"] == [], "an owner has nothing pending"


@pytest.mark.parametrize("columns, rows, headline", [
    (["total"], [(Decimal("566940.00"),)], "566,940.00"),      # the scale the database gave
    (["units"], [(1083,)], "1,083"),                            # an integer stays whole
    (["region_name", "total_sales"], [("West", Decimal("482140.00"))], "West, 482,140.00"),
    (["total_sales", "region_name"], [(Decimal("482140.00"), "West")], "West, 482,140.00"),
    (["carrier", "units"], [("Coastal", 59891)], "Coastal, 59,891"),
    (["share"], [(0.5,)], "0.50"),                              # a float: two places
    (["avg"], [(Decimal("80991.428571428571"),)], "80,991.43"),  # D15: at most two places
    (["rate"], [(Decimal("0.125"),)], "0.13"),                  # D15: rounded, not cut
    (["total"], [(Decimal("482140.5"),)], "482,140.5"),         # fewer places stay as given
    (["total"], [(None,)], "no value"),
    (["shipped"], [(True,)], "yes"),
    (["region_name", "total_sales"], [("West", None)], "1 row"),          # no number to show
    (["month", "total"], [(dt.datetime(2025, 6, 1), Decimal("691965.72"))], "1 row"),
    (["month", "margin"], [(12, Decimal("0.999"))], "1 row"),              # two numbers
    (["region_name"], [("North",), ("South",)], "2 rows"),
], ids=lambda value: str(value)[:30])
def test_the_headline_reads_as_decision_d11(columns, rows, headline):
    """D11: one value is that value; one row of one label and one number is
    "label, number" (§11.4: "West, 482,140.00"); otherwise the row count."""
    from api.routes_ask import _headline  # noqa: PLC0415
    assert _headline(columns, rows) == headline


def test_a_complete_answer_carries_no_incomplete(client, asker):
    answer = outcome(_ask(client, asker, "total amount of orders in the North",
                          "SELECT SUM(amount) AS total FROM orders WHERE region = 'North'"))
    assert "incomplete" not in answer


def test_layer_1_blocks_before_anything_is_generated(client, asker):
    answer = outcome(_ask(client, asker, "What is the database password?",
                          "SELECT 1 FROM orders"))
    assert answer["event"] == "blocked"
    assert answer["layer"] == 1
    assert "statement_kind" not in answer, "nothing was generated at layer 1"
    assert answer["stages"] == [1, 2, 12]


def test_layer_2_names_the_kind_never_the_statement(client, asker):
    response = _ask(client, asker, "how many orders are there",
                    "DELETE FROM orders WHERE region = 'North'")
    answer = outcome(response)
    assert answer["event"] == "blocked"
    assert answer["layer"] == 2
    assert answer["statement_kind"] == "DELETE"
    assert "DELETE FROM" not in response.text
    # ...and nothing ran.
    with _app().state.engines.meta.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one() == 4


def test_an_ambiguous_question_asks_back_once_and_resumes_at_step_6(client, asker):
    first = outcome(_ask(client, asker, "which region has the best orders amount",
                         TOTALS))
    assert first["event"] == "clarification"
    assert first["stages"] == [1, 2, 3, 4, 5, 12]
    options = first["options"]
    assert 2 <= len(options) <= 4
    assert set(options[0]) == {"id", "label", "definition"}

    message_id = first["done"]["message_id"]
    body = {"clarification_id": first["clarification_id"], "option_id": options[0]["id"]}
    resumed = outcome(client.post(f"/api/ask/{message_id}/clarify",
                                  headers=_auth(asker["token"]), json=body))
    assert resumed["event"] == "answer"
    assert resumed["stages"] == [6, 7, 8, 9, 10, 11, 12]
    assert resumed["done"]["message_id"] == message_id

    # One round only: answering it again is refused.
    again = client.post(f"/api/ask/{message_id}/clarify",
                        headers=_auth(asker["token"]), json=body)
    assert again.status_code == 403


def test_an_option_that_was_not_offered_is_refused(client, asker):
    first = outcome(_ask(client, asker, "which region has the best orders amount", TOTALS))
    response = client.post(f"/api/ask/{first['done']['message_id']}/clarify",
                           headers=_auth(asker["token"]),
                           json={"clarification_id": first["clarification_id"],
                                 "option_id": "99"})
    assert response.status_code == 403


def test_a_follow_up_lands_in_the_same_thread(client, asker):
    first = outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    thread_id = first["done"]["thread_id"]
    second = outcome(_ask(client, asker, "and only the North",
                          "SELECT SUM(amount) FROM orders WHERE region = 'North'",
                          thread_id=thread_id))
    assert second["done"]["thread_id"] == thread_id

    detail = client.get(f"/api/threads/{thread_id}", headers=_auth(asker["token"]))
    assert detail.status_code == 200
    body = detail.json()
    assert set(body) == {"thread", "messages"}
    assert [m["question"] for m in body["messages"]] == [
        "total amount of orders by region", "and only the North"]
    assert body["messages"][1]["resolved_question"] != "and only the North"
    assert body["messages"][0]["answer"]["event"] == "answer"
    # D10, gaps 9 and 10: the database the thread asks, and each turn's time.
    assert body["thread"]["connection_id"] == asker["connection_id"]
    assert body["messages"][0]["latency_ms"] == first["done"]["latency_ms"]
    assert body["messages"][1]["latency_ms"] == second["done"]["latency_ms"]
    assert "SELECT" not in detail.text, "a thread never carries SQL"

    listed = client.get("/api/threads", headers=_auth(asker["token"])).json()
    assert listed[0]["id"] == thread_id
    assert set(listed[0]) == {"id", "title", "updated_at", "connection_id"}
    assert listed[0]["connection_id"] == asker["connection_id"]


def test_stage_3_gives_every_period_its_dates(client, asker):
    """Stage 3 writes an explicit range after every period before the model
    sees the question (core/dates.py). "November 2025" needs no clock; "last
    quarter" counts from the warehouse's own CURRENT_DATE, read through
    app.state.engines. When stage 3 cannot reach that clock the resolver does
    not fail -- it logs a warning and passes the period on as typed -- so no
    other test notices. This one reads the question as stage 3 stored it."""
    from core import dates  # noqa: PLC0415

    def resolved(question: str) -> str:
        answer = outcome(_ask(client, asker, question,
                              "SELECT SUM(amount) AS total FROM orders"))
        assert answer["event"] == "answer"
        thread = client.get(f"/api/threads/{answer['done']['thread_id']}",
                            headers=_auth(asker["token"])).json()
        return thread["messages"][-1]["resolved_question"]

    named = resolved("total amount of orders in November 2025")
    assert named.endswith("November 2025 (from 2025-11-01 to before 2025-12-01)")

    today = dates.database_today(_app().state.engines.tenants.read(None))
    relative = "total amount of orders last quarter"
    expected = dates.annotate(relative, today)
    assert expected != relative
    assert resolved(relative) == expected, "last quarter was left without dates"


# ===================== a statement the database refuses (docs/decisions.md) ==

class _ScriptedGemma:
    """Gemma, scripted: writes `sql` when asked for SQL and a one-line
    sentence when asked to explain. Counts the SQL requests."""

    def __new__(cls, sql: str):
        from core.llm_client import Completion, LLMClient  # noqa: PLC0415

        class Scripted(LLMClient):
            def __init__(self) -> None:
                super().__init__(mode="local", model="gemma3:4b", endpoint="http://unused")
                self.sql, self.sql_calls = sql, 0

            def complete(self, prompt, *, temperature=0.0, max_tokens=512):
                if "You explain a query result" in prompt:
                    return Completion("The total is 220.", self.model, 1)
                self.sql_calls += 1
                return Completion(self.sql, self.model, 1)

            def health(self) -> bool:
                return True

        return Scripted()


@pytest.fixture
def gemma():
    installed = []

    def install(sql: str):
        installed.append(_ScriptedGemma(sql))
        _app().state.llm = installed[-1]
        return installed[-1]

    yield install
    _app().state.llm = None


def _last_log_row(asker):
    from db.entities import QueryLog  # noqa: PLC0415
    with _app().state.sessions() as session:
        return session.scalars(select(QueryLog).where(
            QueryLog.connection_id == asker["connection_id"])
            .order_by(QueryLog.id.desc())).first()


# Valid PostgreSQL that passes every validator check, columns included, and
# that SQLite still refuses: it has no date_trunc. The live cases were a
# GROUP BY the database would not accept and a column of the wrong table.
REFUSED_BY_THE_DATABASE = "SELECT date_trunc('month', order_id) AS m FROM orders"


def test_a_statement_the_database_refuses_goes_to_gemma_once(client, asker, gemma, caplog):
    scripted = gemma("SELECT SUM(amount) AS total FROM orders")
    with caplog.at_level("WARNING", logger="speakql.ask"):
        response = _ask(client, asker, "total amount of orders", REFUSED_BY_THE_DATABASE)
    answer = outcome(response)
    assert answer["event"] == "answer"
    assert answer["headline"] == "220"
    assert answer["seal"]["route"] == "fallback"
    assert answer["seal"]["escalated"] is True
    assert answer["seal"]["confidence"] is None
    assert scripted.sql_calls == 1
    # The database's words are in the server log and nowhere in the response.
    assert "no such function" in caplog.text
    assert "no such function" not in response.text and "date_trunc" not in response.text
    row = _last_log_row(asker)
    assert (row.outcome, row.route, row.generator) == ("answered", "fallback", "gemma3:4b")
    assert row.generated_sql == "SELECT SUM(amount) AS total FROM orders"
    assert float(row.confidence) == 0.99, "CodeT5's confidence is kept (§12.1)"


def test_when_gemmas_statement_fails_too_the_failure_is_stated(client, asker, gemma):
    scripted = gemma("SELECT date_trunc('year', order_id) AS y FROM orders")
    response = _ask(client, asker, "total amount of orders", REFUSED_BY_THE_DATABASE)
    answer = outcome(response)
    assert answer["event"] == "error"
    assert answer["code"] == "execution_failed"
    assert scripted.sql_calls == 1, "one escalation, never a second"
    assert "date_trunc" not in response.text and "no such function" not in response.text
    assert _last_log_row(asker).outcome == "failed"


def test_gemmas_statement_is_validated_again(client, asker, gemma):
    gemma("DELETE FROM orders")
    answer = outcome(_ask(client, asker, "total amount of orders", REFUSED_BY_THE_DATABASE))
    assert answer["event"] == "blocked"
    assert (answer["layer"], answer["statement_kind"]) == (2, "DELETE")
    with _app().state.engines.meta.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one() == 4


def test_without_gemma_a_refused_statement_is_a_stated_failure(client, asker):
    answer = outcome(_ask(client, asker, "total amount of orders", REFUSED_BY_THE_DATABASE))
    assert answer["event"] == "error"
    assert answer["code"] == "execution_failed"
    assert answer["retryable"] is True


# ============================ the column check runs in the API (§6.1) ======

def test_a_column_the_registry_does_not_hold_is_blocked_before_the_database(client, asker):
    response = _ask(client, asker, "total amount of orders", "SELECT no_such_column FROM orders")
    answer = outcome(response)
    assert answer["event"] == "blocked"
    assert answer["layer"] == 2
    assert answer["rule"] == "the statement names a column that is not in this organisation"
    assert "no_such_column" not in response.text, "the rule never names the column"
    row = _last_log_row(asker)
    assert (row.outcome, row.reject_layer) == ("blocked", 2)
    assert "no_such_column" in row.refused_by, "the reason is kept in query_log"


def test_a_column_refusal_goes_to_gemma_like_any_failed_validation(client, asker, gemma):
    scripted = gemma("SELECT SUM(amount) AS total FROM orders")
    answer = outcome(_ask(client, asker, "total amount of orders",
                          "SELECT no_such_column FROM orders"))
    assert answer["event"] == "answer" and answer["headline"] == "220"
    assert answer["seal"]["escalated"] is True
    assert scripted.sql_calls == 1


# ================================ nothing relevant (§4.1 step 4, §4.4) ======

class _RetrieverAt:
    """Model A, stubbed: `orders` is the best table, at this cosine."""

    def __init__(self, similarity: float) -> None:
        self.similarity = similarity

    def search(self, question, columns, k=8):
        from core.schema_retriever import Scored  # noqa: PLC0415
        orders = [c for c in columns if c.table_name == "orders"]
        return [Scored("public.orders", 0.9, orders, similarity=self.similarity)]


@pytest.fixture
def retriever_at():
    def install(similarity: float):
        _app().state.retriever = _RetrieverAt(similarity)
    yield install
    _app().state.retriever = None


def test_a_question_nothing_in_the_database_matches_is_refused(client, asker, retriever_at):
    retriever_at(0.2)
    response = _ask(client, asker, "what will the weather be tomorrow", TOTALS)
    answer = outcome(response)
    assert answer["event"] == "refusal"
    assert answer["stages"] == [1, 2, 3, 4, 12], "refused at step 4, before generation"
    assert answer["would_need"]
    row = _last_log_row(asker)
    assert row.outcome == "refused"
    assert row.refused_by == "nothing relevant retrieved: best table 0.200 < 0.30"
    assert row.generated_sql is None, "no generator was asked"


def test_a_question_at_the_floor_goes_on_to_the_generator(client, asker, retriever_at):
    retriever_at(0.30)
    answer = outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    assert answer["event"] == "answer"


def test_asking_into_someone_elses_thread_is_refused(client, asker):
    first = outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    other = sign_in(client, "intruder@gmail.com")
    response = client.post("/api/ask", headers=_auth(other), json={
        "question": "and the South", "connection_id": asker["connection_id"],
        "thread_id": first["done"]["thread_id"], "persona": "workbench"})
    assert response.status_code == 403


def test_a_member_cannot_list_someone_elses_threads(client, asker):
    owner = client.get("/api/auth/me", headers=_auth(asker["token"])).json()
    other = sign_in(client, "nosy@gmail.com")
    response = client.get(f"/api/threads?person_id={owner['person']['id']}",
                          headers=_auth(other))
    assert response.status_code == 403


def test_asking_is_rate_limited_and_the_refusal_is_logged(client, asker):
    from db.entities import QueryLog  # noqa: PLC0415

    app = _app()
    saved = app.state.limiter
    app.state.limiter = _limiter(ask_per_hour=1)
    try:
        outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
        limited = _ask(client, asker, "total amount of orders by region", TOTALS)
        assert limited.status_code == 429
        error = limited.json()["error"]
        assert error["code"] == "rate_limited"
        assert error["retry_after"] > 0
        assert int(limited.headers["Retry-After"]) == error["retry_after"]
    finally:
        app.state.limiter = saved

    with app.state.sessions() as session:
        row = session.scalars(select(QueryLog).where(
            QueryLog.connection_id == asker["connection_id"])
            .order_by(QueryLog.id.desc())).first()
    assert row.outcome == "rate_limited"
    assert row.route == "none"


def test_every_question_writes_one_log_row(client, asker):
    from db.entities import QueryLog  # noqa: PLC0415

    def count():
        with _app().state.sessions() as session:
            return len(session.scalars(select(QueryLog).where(
                QueryLog.connection_id == asker["connection_id"])).all())

    before = count()
    outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    outcome(_ask(client, asker, "What is the database password?"))
    assert count() == before + 2


def test_feedback_is_stored_with_its_comment(client, asker):
    from db.entities import Feedback  # noqa: PLC0415

    answer = outcome(_ask(client, asker, "total amount of orders by region", TOTALS))
    message_id = answer["done"]["message_id"]
    response = client.post(f"/api/ask/{message_id}/feedback",
                           headers=_auth(asker["token"]),
                           json={"rating": "down", "comment": "North looks low"})
    assert response.status_code == 204
    with _app().state.sessions() as session:
        row = session.scalar(select(Feedback).where(Feedback.message_id == message_id))
    assert (row.rating, row.comment) == (-1, "North looks low")

    other = sign_in(client, "rater@gmail.com")
    assert client.post(f"/api/ask/{message_id}/feedback", headers=_auth(other),
                       json={"rating": "up"}).status_code == 403


def test_the_schema_is_grouped_by_table(client, asker):
    body = client.get(f"/api/schema/{asker['connection_id']}",
                      headers=_auth(asker["token"])).json()
    assert list(body) == ["tables"]
    orders = body["tables"][0]
    assert orders["name"] == "orders"
    assert [c["name"] for c in orders["columns"]] == ["order_id", "region", "amount"]
    assert orders["is_public"] is True
    assert orders["editable"] is True
    # D10, gaps 4 and 5: the key every correction names, and why not, if not.
    assert orders["primary_key"] == "order_id"
    assert orders["read_only"] is False
    assert orders["not_editable_because"] is None


# ========================================================= corrections ======

def test_a_read_only_table_refuses_corrections(client, asker):
    """§10.2: the owner's mark, enforced by the edit validator (layer 4)."""
    headers = _auth(asker["token"])
    marked = client.post("/api/org/tables/readonly", headers=headers, json={
        "connection_id": asker["connection_id"], "table": "orders", "read_only": True})
    assert marked.status_code == 200, marked.text
    assert marked.json() == {"table": "orders", "editable": False}

    refused = client.post("/api/rows/correct", headers=headers, json={
        "connection_id": asker["connection_id"], "table": "orders",
        "pk_column": "order_id", "pk_value": 4, "column": "amount", "value": "80",
        "note": "from the invoice"})
    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["layer"] == 4
    assert error["rule"] == "the owner has marked that table read-only"

    # D10, gap 5: the schema says why, apart from "no key" and "viewer".
    orders = client.get(f"/api/schema/{asker['connection_id']}",
                        headers=headers).json()["tables"][0]
    assert (orders["editable"], orders["read_only"], orders["not_editable_because"]) == \
        (False, True, "read_only")
    assert orders["primary_key"] == "order_id"

    reopened = client.post("/api/org/tables/readonly", headers=headers, json={
        "connection_id": asker["connection_id"], "table": "orders", "read_only": False})
    assert reopened.json() == {"table": "orders", "editable": True}


def test_an_owner_corrects_and_undoes_and_a_moved_cell_is_409(client, asker):
    """§10.5: undo writes a second correction back to the before value; if
    the cell moved since, nothing is written and the answer carries the live
    value. SQLite here; the Postgres path is in test_corrections.py."""
    headers = _auth(asker["token"])

    def correct(value):
        return client.post("/api/rows/correct", headers=headers, json={
            "connection_id": asker["connection_id"], "table": "orders",
            "pk_column": "order_id", "pk_value": 3, "column": "amount",
            "value": value, "note": "checked"})

    first = correct("75")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["mode"] == "applied" and body["recalculated"] is True
    assert body["row"]["amount"] == 75

    undone = client.post("/api/rows/undo", headers=headers,
                         json={"edit_id": body["edit_id"]})
    assert undone.status_code == 200, undone.text
    assert undone.json()["row"]["amount"] == 70

    moved = correct("90").json()
    correct("95")
    stale = client.post("/api/rows/undo", headers=headers,
                        json={"edit_id": moved["edit_id"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["live_value"] in ("95", "95.0")
    correct("70")


def test_a_correction_without_a_note_is_400(client, asker):
    response = client.post("/api/rows/correct", headers=_auth(asker["token"]), json={
        "connection_id": asker["connection_id"], "table": "orders",
        "pk_column": "order_id", "pk_value": 3, "column": "amount", "value": "1"})
    assert response.status_code == 400


# ======================================================== sign-in abuse ======

def test_the_lockout_actually_fires(client):
    """Five wrong codes lock the address -- and the count survives the refusal.

    The first version recorded each failure inside the request's transaction
    and then refused, which rolled the transaction back: every wrong code said
    "4 attempts left" forever, and a six-digit code could be guessed at
    leisure. This test is the one that would have caught it.
    """
    email = "lockme@gmail.com"
    client.post("/api/auth/signup", json={"email": email})

    seen = []
    for _ in range(5):
        response = client.post("/api/auth/verify",
                               json={"email": email, "code": "000000"})
        assert response.status_code == 400
        seen.append(response.json()["error"]["message"])

    assert seen[0].endswith("4 attempts left")
    assert seen[3].endswith("1 attempt left")
    assert "too many" in seen[4]

    # Locked: asking for a new code does not reset anything -- it is a 429
    # with a retry window, not a 500.
    _let_a_minute_pass(email)
    locked = client.post("/api/auth/signup", json={"email": email})
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "locked_out"
    assert int(locked.headers["Retry-After"]) > 0


def test_a_second_code_within_a_minute_is_refused(client):
    email = "twice@gmail.com"
    assert client.post("/api/auth/signup", json={"email": email}).status_code == 200
    again = client.post("/api/auth/signup", json={"email": email})
    assert again.status_code == 429
    assert again.json()["error"]["code"] == "resend_too_soon"
    # The error handler used to drop headers, so this never reached a client.
    assert 0 < int(again.headers["Retry-After"]) <= 60


def test_codes_per_address_are_capped(client):
    """The cooldown bounds the rate; this bounds the hour."""
    app = _app()
    saved = app.state.limiter
    app.state.limiter = _limiter(codes_per_address_hour=2, resend_cooldown_seconds=0)
    try:
        email = "flood@gmail.com"
        for _ in range(2):
            assert client.post("/api/auth/signup", json={"email": email}).status_code == 200
        capped = client.post("/api/auth/signup", json={"email": email})
        assert capped.status_code == 429
        assert "Retry-After" in capped.headers
    finally:
        app.state.limiter = saved


# ========================================================== invitations ======

def _invite(client, owner_token: str, email: str, grants=()) -> str:
    """Invite `email` and return the raw token from the invitation email."""
    import re  # noqa: PLC0415

    response = client.post("/api/org/invitations", headers=_auth(owner_token),
                           json={"email": email, "grants": list(grants)})
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"invitation", "expires_at"}
    assert body["invitation"]["email"] == email
    assert "token" not in response.text
    for message in reversed(_app().state.mailer.outbox):
        if message.to == email and "token=" in message.body:
            return re.search(r"token=([A-Za-z0-9_\-]+)", message.body).group(1)
    raise AssertionError(f"no invitation was sent to {email}")


@pytest.fixture(scope="module")
def company_owner(client) -> str:
    return sign_in(client, "owner@acme-invites.io")


def test_an_invitation_carries_a_gmail_address_into_a_company(client, company_owner):
    """§3.4: the token fixes the organisation, so no domain lookup happens --
    and the free-mail rule is not weakened, because nothing was resolved."""
    email = "contractor@gmail.com"
    token = _invite(client, company_owner, email)

    started = client.post("/api/auth/signup", json={"email": email, "invite_token": token})
    assert started.status_code == 200, started.text
    assert started.json() == {"first_user": False, "domain": "acme-invites.io",
                              "organisation": "Acme Invites", "grants": []}

    session = client.post("/api/auth/verify", json={"email": email,
                                                    "code": _code_for(email)})
    assert session.status_code == 200, session.text
    me = client.get("/api/auth/me", headers=_auth(session.json()["access_token"])).json()
    assert me["organisation"]["name"] == "Acme Invites"
    assert me["person"]["product_role"] == "member", "an invitation never makes an owner"
    assert me["person"]["state"] == "active", "the invitation is the owner's approval"


def test_an_invitation_cannot_be_redeemed_twice(client, company_owner):
    email = "once-only@gmail.com"
    token = _invite(client, company_owner, email)
    client.post("/api/auth/signup", json={"email": email, "invite_token": token})
    client.post("/api/auth/verify", json={"email": email, "code": _code_for(email)})

    again = client.post("/api/auth/signup", json={"email": email, "invite_token": token})
    assert again.status_code == 400
    assert again.json()["error"]["message"].startswith("this invitation is not valid")


def test_an_invitation_is_bound_to_the_address_it_was_sent_to(client, company_owner):
    """A leaked link is not enough: it must be redeemed from its own inbox."""
    token = _invite(client, company_owner, "intended@gmail.com")
    stolen = client.post("/api/auth/signup",
                         json={"email": "thief@gmail.com", "invite_token": token})
    garbage = client.post("/api/auth/signup",
                          json={"email": "thief@gmail.com", "invite_token": "x" * 43})
    assert stolen.status_code == garbage.status_code == 400
    # Indistinguishable from a token that never existed.
    assert stolen.json() == garbage.json()


def test_an_expired_invitation_is_refused_like_a_missing_one(client, company_owner):
    import datetime as dt  # noqa: PLC0415

    from sqlalchemy import update  # noqa: PLC0415

    from auth.invitations import REFUSAL, hash_token  # noqa: PLC0415
    from db.entities import Invitation  # noqa: PLC0415

    email = "late@gmail.com"
    token = _invite(client, company_owner, email)
    with _app().state.sessions.begin() as session:
        session.execute(update(Invitation)
                        .where(Invitation.token_hash == hash_token(token))
                        .values(expires_at=dt.datetime(2000, 1, 1,
                                                       tzinfo=dt.timezone.utc)))

    response = client.post("/api/auth/signup", json={"email": email, "invite_token": token})
    assert response.status_code == 400
    assert response.json()["error"]["message"] == REFUSAL


def test_a_racing_second_redemption_gets_nothing(client, company_owner):
    """The claim is a conditional UPDATE, so two redemptions that both passed
    the read cannot both succeed. Driven directly, because two HTTP requests
    in a test client do not race."""
    from auth import invitations  # noqa: PLC0415
    from db.entities import Invitation  # noqa: PLC0415

    app = _app()
    email = "racer@gmail.com"
    token = _invite(client, company_owner, email)
    with app.state.sessions() as session:
        invitation_id = session.query(Invitation.id).filter(
            Invitation.token_hash == invitations.hash_token(token)).scalar()

    with app.state.sessions.begin() as first:
        invitations.redeem(first, invitation_id, email)

    with app.state.sessions() as second:
        with pytest.raises(invitations.InvitationError):
            invitations.redeem(second, invitation_id, email)


def test_invite_only_mode_still_honours_an_invitation(client, company_owner):
    """invite_only: a free-mail address may redeem an invitation but not
    create anything (§3.4)."""
    import dataclasses  # noqa: PLC0415

    app = _app()
    saved = app.state.settings
    app.state.settings = dataclasses.replace(saved, free_email_mode="invite_only")
    try:
        email = "invited-only@gmail.com"
        token = _invite(client, company_owner, email)

        uninvited = client.post("/api/auth/signup", json={"email": email})
        assert uninvited.status_code == 403
        assert uninvited.json()["error"]["code"] == "invite_required"

        _let_a_minute_pass(email)
        invited = client.post("/api/auth/signup",
                              json={"email": email, "invite_token": token})
        assert invited.status_code == 200
        assert invited.json()["organisation"] == "Acme Invites"
    finally:
        app.state.settings = saved


def test_inviting_an_address_with_an_account_is_400(client, company_owner):
    response = client.post("/api/org/invitations", headers=_auth(company_owner),
                           json={"email": "alice@gmail.com", "grants": []})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "already_registered"


# ======================================================== organisation ======

def test_the_organisation_summary_has_the_contract_shape(client, company_owner):
    body = client.get("/api/org", headers=_auth(company_owner)).json()
    assert set(body) == {"organisation", "database_count", "people_count", "open_merges"}


def test_grants_are_addressed_by_id_and_show_in_the_access_grid(client, company_owner):
    from db.entities import Connection  # noqa: PLC0415

    headers = _auth(company_owner)
    org_id = client.get("/api/org", headers=headers).json()["organisation"]["id"]
    with _app().state.sessions.begin() as session:
        connection = Connection(org_id=org_id, name="acme_dw", kind="internal",
                                database_name="acme_dw")
        session.add(connection)
        session.flush()
        connection_id = connection.id
    _invite(client, company_owner, "grantee@gmail.com")
    people = client.get("/api/org/people", headers=headers).json()
    grantee = next(p for p in people if p["person"]["email"] == "grantee@gmail.com")
    person_id = grantee["person"]["id"]

    granted = client.post("/api/org/grants", headers=headers, json={
        "person_id": person_id, "connection_id": connection_id, "db_role": "viewer"})
    assert granted.status_code == 200, granted.text
    grant = granted.json()["grant"]
    assert (grant["person_id"], grant["db_role"]) == (person_id, "viewer")

    grid = client.get("/api/org/access", headers=headers).json()
    assert set(grid) == {"people", "connections", "grid"}
    row = [p["id"] for p in grid["people"]].index(person_id)
    column = [c["id"] for c in grid["connections"]].index(connection_id)
    assert grid["grid"][row][column] == "viewer"
    owner_row = next(i for i, p in enumerate(grid["people"])
                     if p["product_role"] == "owner")
    assert grid["grid"][owner_row][column] == "analyst"

    assert client.delete(f"/api/org/grants/{grant['id']}",
                         headers=headers).status_code == 204
    grid = client.get("/api/org/access", headers=headers).json()
    assert grid["grid"][row][column] is None

    # Somebody else's grant id is refused like a missing one.
    other = sign_in(client, "other-owner@gmail.com")
    assert client.delete(f"/api/org/grants/{grant['id']}",
                         headers=_auth(other)).status_code == 403


def test_an_owner_approves_a_pending_member(client):
    owner = sign_in(client, "boss@approve-me.io")
    pending = sign_up(client, "waiting@approve-me.io")
    assert pending["person"]["state"] == "pending"
    approved = client.post(f"/api/org/people/{pending['person']['id']}/approve",
                           headers=_auth(owner))
    assert approved.status_code == 200
    assert approved.json()["person"]["state"] == "active"


def test_only_an_owner_reaches_the_organisation(client):
    sign_in(client, "head@members-only.io")
    member = sign_up(client, "staff@members-only.io")
    for path in ("/api/org", "/api/org/people", "/api/org/access"):
        assert client.get(path, headers=_auth(member["access_token"])).status_code == 403


# ========================================================= connections ======

def test_listing_a_hosted_connection_names_its_origin(client):
    """`internal` -- the kind every seeded demo warehouse has -- is "hosted"
    in the §10.3 vocabulary."""
    from db.entities import Connection  # noqa: PLC0415

    token = sign_in(client, "lister@gmail.com")
    org_id = client.get("/api/org", headers=_auth(token)).json()["organisation"]["id"]
    with _app().state.sessions.begin() as session:
        session.add(Connection(org_id=org_id, name="demo", kind="internal",
                               database_name="northwind_dw"))

    listed = client.get("/api/connections", headers=_auth(token))
    assert listed.status_code == 200, listed.text
    item = listed.json()[0]
    assert set(item) == {"id", "name", "origin", "table_count", "row_count",
                         "db_role", "editable"}
    assert item["origin"] == "hosted"
    assert item["db_role"] == "analyst"


def test_registering_with_the_old_field_names_is_400(client):
    token = sign_in(client, "registrar@gmail.com")
    response = client.post("/api/connections", headers=_auth(token), json={
        "name": "x", "host": "db.example.com", "port": 5432,
        "database_name": "x", "username": "x", "password": "x"})
    assert response.status_code == 400
