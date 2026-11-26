"""The seven privilege assertions (§9.4).

These run against a live, bootstrapped database. They are the only proof that
the sentence in the viva is true:

    "The read path holds no write privilege of any kind, and every write in
     the system goes through one path that is validated, scoped to a single
     primary key, restricted to tables the owner marked editable, and written
     to the edit log."

Everything above the database can be re-read and re-reasoned about. These
assertions ask Postgres itself, which cannot be argued with -- and, as §9.4
requires, they ask what a role can actually use (has_table_privilege,
has_column_privilege), not only what was granted to it by name. Where a
refusal can be shown, it is also shown for real, inside a transaction that is
rolled back.

    make bootstrap && make test-privileges

The seven are numbered as §9.4 numbers them. After them comes the template
every hosted database is copied from (§9.1), which the first assertion relies
on for every database an upload creates.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from db.privileges import account_can_write

# The runtime roles of §9.2: every role but speakql_owner, which only
# bootstrap holds.
RUNTIME_ROLES = ("speakql_app", "speakql_ro", "speakql_write",
                 "speakql_edits_rw", "speakql_upload_ddl")
HOSTED_ROLES = ("speakql_ro", "speakql_write", "speakql_edits_rw",
                "speakql_upload_ddl")

# Databases on this server that are not hosted databases (§9.1).
# speakql_uploads is the Revision 5 shared upload database; §8.2 removes it
# (Step 5 item 4) and until then it is not a hosted database either.
NOT_HOSTED = ("postgres", "speakql_meta", "speakql_template", "speakql_uploads")
PROBE_PREFIX = "speakql_privtest_"

WRITES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE")


def _dsn(env_name: str) -> str:
    dsn = os.environ.get(env_name, "").strip()
    # Not merely "set": test_api.py points every DSN at in-memory SQLite when
    # it is collected first, and these questions only Postgres can answer.
    if not dsn.startswith("postgresql"):
        pytest.skip(f"{env_name} does not point at Postgres; run "
                    "`make bootstrap && make test-privileges`")
    return dsn


def _engine(env_name: str, database: str | None = None, **kwargs):
    """A role's own DSN, optionally on another database -- exactly what
    db/tenant_engine.py builds per connection. No connect options: what is
    tested is what the server enforces, not what a client asked for."""
    url = make_url(_dsn(env_name))
    if database:
        url = url.set(database=database)
    return create_engine(url, future=True, **kwargs)


@pytest.fixture(scope="module")
def hosted() -> list[str]:
    """Every hosted database on this server, asked of the server itself, so a
    database an upload created is checked without anyone listing it here."""
    engine = _engine("RO_DSN")
    try:
        with engine.connect() as conn:
            names = conn.execute(text(
                "SELECT datname FROM pg_database "
                "WHERE NOT datistemplate AND datname <> ALL(:skip) "
                "AND datname NOT LIKE :probe ORDER BY datname"
            ), {"skip": list(NOT_HOSTED), "probe": PROBE_PREFIX + "%"}).scalars().all()
    finally:
        engine.dispose()
    assert {"northwind_dw", "harbor_dw"} <= set(names), (
        f"the seeded warehouses are missing: {names}")
    return list(names)


def _tables(conn, schema: str) -> list[str]:
    """Every base table in a schema, from the catalog -- which every role can
    read -- rather than information_schema, which hides the tables a role
    holds nothing on."""
    return conn.execute(text(
        "SELECT quote_ident(n.nspname) || '.' || quote_ident(c.relname) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = :schema AND c.relkind IN ('r', 'p') ORDER BY 1"
    ), {"schema": schema}).scalars().all()


# The oid of the table named :t, as _tables() spells it, read from the catalog.
_OID = ("(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE quote_ident(n.nspname) || '.' || quote_ident(c.relname) = :t)")


def _refused(conn, statement: str) -> str:
    """Run one statement inside a transaction that is always rolled back, and
    return the server's refusal. Fails the test if the server accepted it."""
    if conn.in_transaction():
        conn.rollback()
    with conn.begin() as tx:
        try:
            conn.execute(text(statement))
        except DBAPIError as exc:
            message = str(exc.orig).lower()
        else:
            message = ""
        finally:
            tx.rollback()
    assert message, f"the server accepted: {statement}"
    return message


def _accepted(conn, *statements: str) -> None:
    """The same, for statements that must be allowed, run in order in one
    transaction. Rolled back as well: no test leaves anything changed."""
    if conn.in_transaction():
        conn.rollback()
    with conn.begin() as tx:
        try:
            for statement in statements:
                conn.execute(text(statement))
        finally:
            tx.rollback()


# ---------------------------------------------------------------- 1 of 7 ----
def test_1_read_role_reads_every_hosted_public_schema(hosted):
    """speakql_ro reads every table of every hosted public schema. A suite
    that only proves refusals passes just as happily against a database that
    is simply broken, so this one proves the read path works at all."""
    for database in hosted:
        engine = _engine("RO_DSN", database)
        try:
            with engine.connect() as conn:
                tables = _tables(conn, "public")
                assert tables, f"{database}: no tables in public"
                for table in tables:
                    assert conn.execute(text(
                        "SELECT has_table_privilege(current_user, :t, 'SELECT')"
                    ), {"t": table}).scalar_one(), f"{database}: cannot read {table}"
                    conn.execute(text(f"SELECT 1 FROM {table} LIMIT 1"))
                # the overlay tables too, which the read path applies (§7.3)
                for table in _tables(conn, "member_edits"):
                    assert conn.execute(text(
                        "SELECT has_table_privilege(current_user, :t, 'SELECT')"
                    ), {"t": table}).scalar_one(), f"{database}: cannot read {table}"
        finally:
            engine.dispose()


def test_1_read_role_cannot_write_to_any_table_anywhere(hosted):
    """No INSERT, UPDATE, DELETE or TRUNCATE on any table in any schema of
    any hosted database -- nor an INSERT or UPDATE granted on a column only,
    nor CREATE on a schema."""
    for database in hosted:
        engine = _engine("RO_DSN", database)
        try:
            with engine.connect() as conn:
                held = conn.execute(text("""
                    SELECT n.nspname || '.' || c.relname || ': ' || p.priv
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    CROSS JOIN unnest(ARRAY['INSERT','UPDATE','DELETE','TRUNCATE']) AS p(priv)
                    WHERE c.relkind IN ('r', 'p')
                      AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                      AND n.nspname NOT LIKE 'pg\\_%'
                      AND (has_table_privilege(current_user, c.oid, p.priv)
                           OR (p.priv IN ('INSERT', 'UPDATE')
                               AND has_any_column_privilege(current_user, c.oid, p.priv)))
                """)).scalars().all()
                assert not held, f"{database}: speakql_ro can write: {held}"
                assert account_can_write(conn) is None, database
        finally:
            engine.dispose()


def test_1_read_role_transactions_are_read_only_at_the_server():
    """Set on the role (sql/00_roles.sql), not by the client: this connection
    passes no options, and still every transaction is read-only. Defence in
    depth below the grants, which already refuse every write."""
    engine = _engine("RO_DSN")
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SHOW default_transaction_read_only")).scalar_one() == "on"
            message = _refused(conn, "CREATE TEMP TABLE should_not_exist (x int)")
        assert "read-only" in message, message
    finally:
        engine.dispose()


# ---------------------------------------------------------------- 2 of 7 ----
_COLUMNS = text("""
    SELECT quote_ident(n.nspname) || '.' || quote_ident(c.relname) AS tbl,
           quote_ident(a.attname) AS col,
           EXISTS (SELECT 1 FROM pg_constraint k
                   WHERE k.conrelid = c.oid AND k.contype = 'p'
                     AND a.attnum = ANY(k.conkey)) AS is_key,
           EXISTS (SELECT 1 FROM pg_constraint k
                   WHERE k.conrelid = c.oid AND k.contype = 'p') AS has_key,
           has_column_privilege(current_user, c.oid, a.attnum, 'UPDATE') AS can_update,
           has_column_privilege(current_user, c.oid, a.attnum, 'SELECT') AS can_select
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
    ORDER BY 1, a.attnum
""")


def test_2_write_role_updates_non_key_columns_and_nothing_else(hosted):
    """On every hosted table with a primary key: SELECT and UPDATE on every
    column except the key. On the key, and on a table without a key: no
    UPDATE. Nowhere: INSERT, DELETE or TRUNCATE (§9.2)."""
    for database in hosted:
        engine = _engine("WRITE_DSN", database)
        try:
            with engine.connect() as conn:
                rows = conn.execute(_COLUMNS).mappings().all()
                assert rows, f"{database}: no public columns"
                for r in rows:
                    where = f"{database}: {r['tbl']}.{r['col']}"
                    if r["has_key"] and not r["is_key"]:
                        assert r["can_update"], f"{where}: speakql_write cannot UPDATE it"
                        assert r["can_select"], f"{where}: speakql_write cannot SELECT it"
                    else:
                        assert not r["can_update"], (
                            f"{where}: speakql_write can UPDATE a "
                            f"{'key column' if r['is_key'] else 'column of a table without a key'}")
                for table in sorted({r["tbl"] for r in rows}):
                    for privilege in ("INSERT", "DELETE", "TRUNCATE"):
                        assert not conn.execute(text(
                            "SELECT has_table_privilege(current_user, :t, :p)"
                        ), {"t": table, "p": privilege}).scalar_one(), (
                            f"{database}: speakql_write holds {privilege} on {table}")
                # and nothing at all on the overlay tables
                for table in _tables(conn, "member_edits"):
                    for privilege in ("SELECT",) + WRITES:
                        assert not conn.execute(text(
                            "SELECT has_table_privilege(current_user, :t, :p)"
                        ), {"t": table, "p": privilege}).scalar_one(), (
                            f"{database}: speakql_write holds {privilege} on {table}")
        finally:
            engine.dispose()


def test_2_write_role_is_refused_by_the_server():
    """The same rule, shown rather than read off the catalog: every statement
    is rolled back, and the UPDATE that is allowed matches no row."""
    engine = _engine("WRITE_DSN", "northwind_dw")
    try:
        with engine.connect() as conn:
            _accepted(conn, "UPDATE public.orders SET amount = amount WHERE false")
            for statement in (
                "UPDATE public.orders SET order_id = order_id WHERE false",
                "INSERT INTO public.orders SELECT * FROM public.orders WHERE false",
                "DELETE FROM public.orders WHERE false",
                "TRUNCATE public.orders",
                "CREATE TABLE public.should_not_exist (x int)",
            ):
                message = _refused(conn, statement)
                assert "permission denied" in message, (statement, message)
    finally:
        engine.dispose()


# ---------------------------------------------------------------- 3 of 7 ----
def test_3_edits_role_writes_overlays_and_nothing_on_public(hosted):
    """speakql_edits_rw creates and writes its overlay tables in
    member_edits, and holds no privilege of any kind on public -- so a bug in
    the overlay code cannot reach a real row even if it tries."""
    for database in hosted:
        engine = _engine("EDITS_DSN", database)
        try:
            with engine.connect() as conn:
                assert conn.execute(text(
                    "SELECT has_schema_privilege(current_user, 'member_edits', 'CREATE')"
                )).scalar_one(), f"{database}: speakql_edits_rw cannot create overlays"
                assert not conn.execute(text(
                    "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
                )).scalar_one(), f"{database}: speakql_edits_rw can create in public"
                # By oid, not by name: a role with no USAGE on public cannot
                # even resolve 'public.x', which is the point, but would make
                # a name-based check fail with "permission denied for schema".
                for table in _tables(conn, "public"):
                    for privilege in ("SELECT", "REFERENCES", "TRIGGER") + WRITES:
                        assert not conn.execute(text(
                            f"SELECT has_table_privilege(current_user, {_OID}, :p)"
                        ), {"t": table, "p": privilege}).scalar_one(), (
                            f"{database}: speakql_edits_rw holds {privilege} on {table}")
                    for privilege in ("SELECT", "INSERT", "UPDATE"):
                        assert not conn.execute(text(
                            f"SELECT has_any_column_privilege(current_user, {_OID}, :p)"
                        ), {"t": table, "p": privilege}).scalar_one(), (
                            f"{database}: speakql_edits_rw holds {privilege} on a column of {table}")
                for table in _tables(conn, "member_edits"):
                    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                        assert conn.execute(text(
                            "SELECT has_table_privilege(current_user, :t, :p)"
                        ), {"t": table, "p": privilege}).scalar_one(), (
                            f"{database}: speakql_edits_rw lacks {privilege} on its {table}")
        finally:
            engine.dispose()


def test_3_edits_role_is_refused_on_public_and_writes_its_own_overlay():
    """Shown for real, rolled back: an overlay table can be made and written;
    a warehouse table can be neither read nor written."""
    probe = f"member_edits.{PROBE_PREFIX}{uuid.uuid4().hex[:8]}"
    engine = _engine("EDITS_DSN", "northwind_dw")
    try:
        with engine.connect() as conn:
            _accepted(conn,
                      f"CREATE TABLE {probe} (pk_value text, column_name text, after_value text)",
                      f"INSERT INTO {probe} VALUES ('1', 'amount', '2')",
                      f"UPDATE {probe} SET after_value = '3'",
                      f"DELETE FROM {probe}")
            for statement in (
                "SELECT 1 FROM public.orders LIMIT 1",
                "UPDATE public.orders SET amount = amount WHERE false",
                "CREATE TABLE public.should_not_exist (x int)",
            ):
                message = _refused(conn, statement)
                assert "permission denied" in message, (statement, message)
    finally:
        engine.dispose()


def test_3_edits_role_is_a_member_of_no_role():
    """A member of no other role, so it inherits nothing (§9.2)."""
    engine = _engine("EDITS_DSN")
    try:
        with engine.connect() as conn:
            held = conn.execute(text(
                "SELECT r.rolname FROM pg_auth_members m "
                "JOIN pg_roles r ON r.oid = m.roleid "
                "JOIN pg_roles me ON me.oid = m.member "
                "WHERE me.rolname = 'speakql_edits_rw'"
            )).scalars().all()
    finally:
        engine.dispose()
    assert not held, f"speakql_edits_rw is a member of {held}"


# ---------------------------------------------------------------- 4 of 7 ----
def test_4_the_api_environment_holds_no_bootstrap_credentials():
    """No BOOTSTRAP_DSN, and no owner DSN with a value: the API cannot open
    an owner connection because nothing in its environment describes one.
    Settings has nowhere to put one either."""
    from app.config import Settings  # noqa: PLC0415

    assert "BOOTSTRAP_DSN" not in os.environ
    assert not os.environ.get("SPEAKQL_OWNER_DSN", "").strip(), (
        "SPEAKQL_OWNER_DSN has a value in the API's environment")
    fields = set(Settings.__dataclass_fields__)
    leaked = {f for f in fields
              if "owner" in f.lower() or "superuser" in f.lower() or "bootstrap" in f.lower()}
    assert not leaked, f"Settings exposes a privileged DSN: {leaked}"


def test_4_no_runtime_role_creates_a_role_and_only_uploads_create_a_database():
    """Only speakql_upload_ddl may create a database -- a new copy of the
    template, for a "new database" upload (§8.2). No runtime role may create
    a role, bypass row security or act as a superuser."""
    engine = _engine("RO_DSN")
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT rolname, rolcreatedb, rolcreaterole, rolsuper, rolbypassrls "
                "FROM pg_roles WHERE rolname = ANY(:roles)"
            ), {"roles": list(RUNTIME_ROLES)}).mappings().all()
    finally:
        engine.dispose()

    found = {row["rolname"] for row in rows}
    assert found == set(RUNTIME_ROLES), f"missing roles: {set(RUNTIME_ROLES) - found}"
    for row in rows:
        name = row["rolname"]
        assert not row["rolcreaterole"], f"{name} can create roles"
        assert not row["rolsuper"], f"{name} is a superuser"
        assert not row["rolbypassrls"], f"{name} bypasses row security"
        assert row["rolcreatedb"] == (name == "speakql_upload_ddl"), (
            f"{name}: CREATEDB is {row['rolcreatedb']}")


# ---------------------------------------------------------------- 5 of 7 ----
def test_5_the_application_role_cannot_read_any_hosted_database(hosted):
    """speakql_app owns the metadata and nothing else: no CONNECT on any
    hosted database, and no SELECT on any of its tables."""
    for database in hosted:
        engine = _engine("RO_DSN", database)
        try:
            with engine.connect() as conn:
                assert not conn.execute(text(
                    "SELECT has_database_privilege('speakql_app', current_database(), 'CONNECT')"
                )).scalar_one(), f"speakql_app can connect to {database}"
                for table in _tables(conn, "public"):
                    assert not conn.execute(text(
                        "SELECT has_table_privilege('speakql_app', :t, 'SELECT')"
                    ), {"t": table}).scalar_one(), f"speakql_app can read {database}: {table}"
        finally:
            engine.dispose()


@pytest.mark.parametrize("env_name, role", [
    ("RO_DSN", "speakql_ro"), ("WRITE_DSN", "speakql_write"),
    ("EDITS_DSN", "speakql_edits_rw"), ("UPLOADS_DSN", "speakql_upload_ddl"),
])
def test_5_no_hosted_database_role_can_log_in_to_speakql_meta(env_name, role):
    """speakql_meta holds every organisation's registry, grants and logs.
    Bootstrap revokes PostgreSQL's default CONNECT from PUBLIC, so only
    speakql_app may connect. Asked of the catalog, then tried."""
    engine = _engine(env_name)
    try:
        with engine.connect() as conn:
            assert not conn.execute(text(
                "SELECT has_database_privilege(:r, 'speakql_meta', 'CONNECT')"
            ), {"r": role}).scalar_one(), f"{role} can connect to speakql_meta"
    finally:
        engine.dispose()

    meta = _engine(env_name, "speakql_meta")
    try:
        with pytest.raises(DBAPIError) as caught:
            with meta.connect():
                pass
        assert "permission denied" in str(caught.value).lower()
    finally:
        meta.dispose()


# ---------------------------------------------------------------- 6 of 7 ----
def test_6_every_registered_external_account_still_holds_no_write():
    """The registration check of §8.3, asked again of every external account
    already stored -- the same function, so the two cannot drift apart. An
    account given a write privilege after it was registered fails here."""
    meta = _engine("META_DSN")
    try:
        with meta.connect() as conn:
            ids = conn.execute(text(
                "SELECT id FROM connections WHERE kind = 'external' ORDER BY id"
            )).scalars().all()
    finally:
        meta.dispose()
    if not ids:
        return  # nothing registered: true of every account there is

    from sqlalchemy.orm import Session  # noqa: PLC0415

    from app.config import load  # noqa: PLC0415
    from db.engines import Engines  # noqa: PLC0415
    from db.entities import Connection  # noqa: PLC0415

    engines = Engines(load())
    try:
        with Session(engines.meta) as session:
            for connection in session.query(Connection).filter(Connection.id.in_(ids)):
                with engines.tenants.read(connection).connect() as conn:
                    reason = account_can_write(conn)
                assert reason is None, f"connection {connection.id}: {reason}"
    finally:
        engines.dispose()


@pytest.mark.parametrize("env_name, can_write", [
    ("RO_DSN", False), ("WRITE_DSN", True), ("EDITS_DSN", True), ("UPLOADS_DSN", True),
])
def test_6_the_check_tells_a_reading_account_from_a_writing_one(env_name, can_write):
    """The check itself, on accounts whose answer is known: the read role
    passes; the write role (column grants only), the overlay role (CREATE on
    member_edits) and the upload role (CREATEDB) are each caught."""
    engine = _engine(env_name, "northwind_dw" if env_name != "UPLOADS_DSN" else None)
    try:
        with engine.connect() as conn:
            reason = account_can_write(conn)
    finally:
        engine.dispose()
    assert (reason is not None) == can_write, reason
    if env_name == "WRITE_DSN":
        assert "public.orders" in reason, reason  # §8.3: the tables are named


# ---------------------------------------------------------------- 7 of 7 ----
def test_7_the_two_tenants_warehouses_answer_differently():
    """If these agreed, a question run on the wrong tenant's warehouse would
    return the right-looking answer and no test could tell. They must differ
    -- scripts/seed_warehouse.py generates each from its own seed."""
    answers = {}
    for database in ("northwind_dw", "harbor_dw"):
        engine = _engine("RO_DSN", database)
        try:
            with engine.connect() as conn:
                answers[database] = (
                    conn.execute(text("SELECT current_database()")).scalar_one(),
                    conn.execute(text(
                        "SELECT string_agg(region_name, ',' ORDER BY region_id) "
                        "FROM public.regions")).scalar_one(),
                    conn.execute(text("SELECT sum(amount) FROM public.orders")).scalar_one(),
                )
        finally:
            engine.dispose()

    northwind, harbor = answers["northwind_dw"], answers["harbor_dw"]
    assert northwind[0] == "northwind_dw" and harbor[0] == "harbor_dw"
    assert northwind[1] != harbor[1], "the two tenants have the same regions"
    assert northwind[2] != harbor[2], "the two tenants have the same order totals"
    assert harbor[1].startswith("Harbor ")


# ------------------------------------------------- the template (§9.1) ----
def test_a_copy_of_the_template_starts_with_the_hosted_grants():
    """Every hosted database an upload creates is a copy of speakql_template
    (§8.2), so the first assertion holds for it only if the copy starts with
    the schemas, schema grants and default privileges of §9.1. Made as
    speakql_upload_ddl -- the one role that may -- checked, then dropped."""
    name = f"{PROBE_PREFIX}{uuid.uuid4().hex[:12]}"
    uploads = _engine("UPLOADS_DSN", isolation_level="AUTOCOMMIT")
    try:
        with uploads.connect() as conn:
            assert conn.execute(text(
                "SELECT datistemplate FROM pg_database WHERE datname = 'speakql_template'"
            )).scalar_one(), "speakql_template is not marked as a template"
            conn.execute(text(f'CREATE DATABASE "{name}" TEMPLATE speakql_template'))

        copy = _engine("UPLOADS_DSN", name)
        try:
            with copy.connect() as conn:
                def holds(role: str, schema_name: str, privilege: str) -> bool:
                    return conn.execute(text(
                        "SELECT has_schema_privilege(:r, :s, :p)"
                    ), {"r": role, "s": schema_name, "p": privilege}).scalar_one()

                assert holds("speakql_ro", "public", "USAGE")
                assert not holds("speakql_ro", "public", "CREATE")
                assert holds("speakql_write", "public", "USAGE")
                assert not holds("speakql_write", "public", "CREATE")
                assert holds("speakql_upload_ddl", "public", "CREATE")
                assert not holds("public", "public", "USAGE"), "PUBLIC keeps USAGE on public"
                assert not holds("public", "public", "CREATE"), "PUBLIC keeps CREATE on public"
                assert not holds("speakql_edits_rw", "public", "USAGE")
                assert holds("speakql_edits_rw", "member_edits", "CREATE")
                assert holds("speakql_ro", "member_edits", "USAGE")
                assert not holds("speakql_ro", "member_edits", "CREATE")

                defaults = set(conn.execute(text(
                    "SELECT pg_get_userbyid(d.defaclrole) || ' ' || n.nspname "
                    "FROM pg_default_acl d JOIN pg_namespace n ON n.oid = d.defaclnamespace "
                    "WHERE d.defaclobjtype = 'r' AND d.defaclacl::text LIKE '%speakql_ro=r/%'"
                )).scalars())
                assert defaults == {"speakql_upload_ddl public", "speakql_edits_rw member_edits"}

                # and the default privilege does what it says: a table the
                # upload role makes is readable by the read path at once
                conn.execute(text("CREATE TABLE public.probe (x int)"))
                assert conn.execute(text(
                    "SELECT has_table_privilege('speakql_ro', 'public.probe', 'SELECT')"
                )).scalar_one()
                conn.commit()
        finally:
            copy.dispose()
    finally:
        with uploads.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        uploads.dispose()


# ---------------------------------------------------- at startup (D14) ----
def test_the_api_checks_the_seven_assertions_before_it_starts():
    """§9.4 "at every startup": the same seven, asked of the catalog with each
    runtime role's own login, by the module the API runs before it serves."""
    _dsn("META_DSN")
    from app.config import load  # noqa: PLC0415
    from db import assertions  # noqa: PLC0415
    from db.engines import Engines  # noqa: PLC0415
    from db.session import SessionFactory  # noqa: PLC0415

    settings = load()
    engines = Engines(settings)
    try:
        assertions.run(settings, engines, SessionFactory(engines.meta))
    finally:
        engines.dispose()


def test_a_failing_assertion_stops_the_api_from_starting(monkeypatch):
    """D14: if any one fails, the API does not start, and says which."""
    _dsn("META_DSN")
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from app.main import app  # noqa: PLC0415
    from db import assertions  # noqa: PLC0415

    def fail(*_args, **_kwargs):
        raise assertions.AssertionFailed("privilege assertion 2 (§9.4) failed: probe")

    monkeypatch.setattr(assertions, "run", fail)
    with pytest.raises(assertions.AssertionFailed, match="assertion 2"):
        with TestClient(app):
            pass
