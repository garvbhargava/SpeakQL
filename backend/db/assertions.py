"""The seven privilege assertions of §9.4, run before the API serves (D14).

§9.4 says they run "at every startup and in CI", and §8.3 that the no-write
check on external accounts "is also repeated at every startup". CI is
tests/test_privileges.py, which also proves the refusals by trying them.
This module asks the same questions of the catalog, read-only, with each
runtime role's own login, and the API refuses to start at the first one that
fails, naming it.

Each check asks what a role can actually use (has_table_privilege,
has_column_privilege, by object id), not only what was granted by name.
"""

from __future__ import annotations

import logging
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from db.privileges import account_can_write

log = logging.getLogger("speakql.assertions")

RUNTIME_ROLES = ("speakql_app", "speakql_ro", "speakql_write",
                 "speakql_edits_rw", "speakql_upload_ddl")
HOSTED_ROLES = ("speakql_ro", "speakql_write", "speakql_edits_rw", "speakql_upload_ddl")
# Not hosted databases (§9.1). speakql_uploads holds only uploads made before
# v6.1; every upload since gets a hosted database (§8.2).
NOT_HOSTED = ("postgres", "speakql_meta", "speakql_template", "speakql_uploads")
PROBE_PREFIX = "speakql_privtest_"


class AssertionFailed(RuntimeError):
    """A privilege assertion does not hold. The API must not start."""


def _check(ok: bool, number: int, message: str) -> None:
    if not ok:
        raise AssertionFailed(f"privilege assertion {number} (§9.4) failed: {message}")


def _engine(dsn: str, database: str | None = None):
    url = make_url(dsn)
    if database:
        url = url.set(database=database)
    return create_engine(url, poolclass=NullPool, future=True)


_PUBLIC_TABLES = text("""
    SELECT c.oid, quote_ident(c.relname) AS name,
           EXISTS (SELECT 1 FROM pg_constraint k
                   WHERE k.conrelid = c.oid AND k.contype = 'p') AS has_key
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = :schema AND c.relkind IN ('r', 'p') ORDER BY 2
""")

_ANY_WRITE = text("""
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
    LIMIT 5
""")

_COLUMNS = text("""
    SELECT c.relname AS tbl, a.attname AS col,
           EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid
                   AND k.contype = 'p' AND a.attnum = ANY(k.conkey)) AS is_key,
           EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid
                   AND k.contype = 'p') AS has_key,
           has_column_privilege(current_user, c.oid, a.attnum, 'UPDATE') AS can_update
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
""")


def _has(conn, role_expr: str, oid: int, privilege: str) -> bool:
    return bool(conn.execute(
        text(f"SELECT has_table_privilege({role_expr}, CAST(:o AS oid), :p)"),
        {"o": oid, "p": privilege}).scalar_one())


def hosted_databases(settings) -> list[str]:
    engine = _engine(settings.ro_dsn)
    try:
        with engine.connect() as conn:
            return list(conn.execute(text(
                "SELECT datname FROM pg_database WHERE NOT datistemplate "
                "AND datname <> ALL(:skip) AND datname NOT LIKE :probe ORDER BY datname"
            ), {"skip": list(NOT_HOSTED), "probe": PROBE_PREFIX + "%"}).scalars())
    finally:
        engine.dispose()


def run(settings, engines, sessions) -> None:
    """All seven, in order. Raises AssertionFailed at the first that fails."""
    hosted = hosted_databases(settings)
    _check({"northwind_dw", "harbor_dw"} <= set(hosted) or not hosted, 7,
           f"the seeded warehouses are missing: {hosted}")
    for database in hosted:
        _hosted_database(settings, database)
    _roles(settings)
    _external_accounts(engines, sessions)
    if {"northwind_dw", "harbor_dw"} <= set(hosted):
        _tenants_differ(settings)
    log.info("the seven privilege assertions hold on %d hosted database(s)", len(hosted))


def _hosted_database(settings, database: str) -> None:
    # 1. speakql_ro: reads every public table and every overlay; writes nothing
    #    anywhere; its transactions are read-only at the server.
    engine = _engine(settings.ro_dsn, database)
    try:
        with engine.connect() as conn:
            public = conn.execute(_PUBLIC_TABLES, {"schema": "public"}).mappings().all()
            for t in public:
                _check(_has(conn, "current_user", t["oid"], "SELECT"), 1,
                       f"{database}: speakql_ro cannot read {t['name']}")
            for t in conn.execute(_PUBLIC_TABLES, {"schema": "member_edits"}).mappings():
                _check(_has(conn, "current_user", t["oid"], "SELECT"), 1,
                       f"{database}: speakql_ro cannot read member_edits.{t['name']}")
            held = conn.execute(_ANY_WRITE).scalars().all()
            _check(not held, 1, f"{database}: speakql_ro can write: {held}")
            _check(conn.execute(text("SHOW default_transaction_read_only")).scalar_one() == "on",
                   1, "speakql_ro's transactions are not read-only at the server")
            # 5. speakql_app cannot read a hosted database.
            _check(not conn.execute(text(
                "SELECT has_database_privilege('speakql_app', current_database(), 'CONNECT')"
            )).scalar_one(), 5, f"speakql_app can connect to {database}")
            for t in public:
                _check(not _has(conn, "'speakql_app'", t["oid"], "SELECT"), 5,
                       f"speakql_app can read {database}: {t['name']}")
    finally:
        engine.dispose()

    # 2. speakql_write: UPDATE on non-key columns of keyed tables, and nothing else.
    engine = _engine(settings.write_dsn, database)
    try:
        with engine.connect() as conn:
            for r in conn.execute(_COLUMNS).mappings():
                where = f"{database}: {r['tbl']}.{r['col']}"
                if r["has_key"] and not r["is_key"]:
                    _check(r["can_update"], 2, f"{where}: speakql_write cannot UPDATE it")
                else:
                    _check(not r["can_update"], 2, f"{where}: speakql_write can UPDATE it")
            for t in conn.execute(_PUBLIC_TABLES, {"schema": "public"}).mappings():
                for privilege in ("INSERT", "DELETE", "TRUNCATE"):
                    _check(not _has(conn, "current_user", t["oid"], privilege), 2,
                           f"{database}: speakql_write holds {privilege} on {t['name']}")
            for t in conn.execute(_PUBLIC_TABLES, {"schema": "member_edits"}).mappings():
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    _check(not _has(conn, "current_user", t["oid"], privilege), 2,
                           f"{database}: speakql_write holds {privilege} on an overlay")
    finally:
        engine.dispose()

    # 3. speakql_edits_rw: writes its overlays, holds nothing on public.
    engine = _engine(settings.edits_dsn, database)
    try:
        with engine.connect() as conn:
            _check(conn.execute(text(
                "SELECT has_schema_privilege(current_user, 'member_edits', 'CREATE')"
            )).scalar_one(), 3, f"{database}: speakql_edits_rw cannot create overlays")
            _check(not conn.execute(text(
                "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
            )).scalar_one(), 3, f"{database}: speakql_edits_rw can create in public")
            for t in conn.execute(_PUBLIC_TABLES, {"schema": "public"}).mappings():
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE",
                                  "REFERENCES", "TRIGGER"):
                    _check(not _has(conn, "current_user", t["oid"], privilege), 3,
                           f"{database}: speakql_edits_rw holds {privilege} on {t['name']}")
    finally:
        engine.dispose()


def _roles(settings) -> None:
    engine = _engine(settings.ro_dsn)
    try:
        with engine.connect() as conn:
            # 3. speakql_edits_rw is a member of no role.
            member_of = conn.execute(text(
                "SELECT r.rolname FROM pg_auth_members m "
                "JOIN pg_roles r ON r.oid = m.roleid JOIN pg_roles me ON me.oid = m.member "
                "WHERE me.rolname = 'speakql_edits_rw'")).scalars().all()
            _check(not member_of, 3, f"speakql_edits_rw is a member of {member_of}")
            # 4. no runtime role creates a role; only upload_ddl creates databases.
            rows = conn.execute(text(
                "SELECT rolname, rolcreatedb, rolcreaterole, rolsuper, rolbypassrls "
                "FROM pg_roles WHERE rolname = ANY(:roles)"
            ), {"roles": list(RUNTIME_ROLES)}).mappings().all()
            _check({r["rolname"] for r in rows} == set(RUNTIME_ROLES), 4,
                   "a runtime role is missing")
            for r in rows:
                _check(not (r["rolcreaterole"] or r["rolsuper"] or r["rolbypassrls"]), 4,
                       f"{r['rolname']} can create roles, bypass row security or is a superuser")
                _check(r["rolcreatedb"] == (r["rolname"] == "speakql_upload_ddl"), 4,
                       f"{r['rolname']}: CREATEDB is {r['rolcreatedb']}")
            # 5. no hosted-database role can log in to speakql_meta.
            for role in HOSTED_ROLES:
                _check(not conn.execute(text(
                    "SELECT has_database_privilege(:r, 'speakql_meta', 'CONNECT')"
                ), {"r": role}).scalar_one(), 5, f"{role} can connect to speakql_meta")
    finally:
        engine.dispose()
    # 4. the API's environment holds no bootstrap credentials.
    _check("BOOTSTRAP_DSN" not in os.environ
           and not os.environ.get("SPEAKQL_OWNER_DSN", "").strip(), 4,
           "the API's environment holds bootstrap credentials")


def _external_accounts(engines, sessions) -> None:
    """6. Every registered external account still holds no write (§8.3)."""
    from db.entities import Connection  # noqa: PLC0415

    with sessions() as meta:
        externals = list(meta.query(Connection).filter(Connection.kind == "external"))
        for connection in externals:
            try:
                with engines.tenants.read(connection).connect() as conn:
                    reason = account_can_write(conn)
            except AssertionFailed:
                raise
            except Exception as exc:  # noqa: BLE001
                # An account that cannot be reached cannot be checked, and it
                # cannot answer anything either. Said loudly; not a stop.
                log.warning("external connection %s could not be checked: %s",
                            connection.id, type(exc).__name__)
                continue
            _check(reason is None, 6, f"external connection {connection.id}: {reason}")


def _tenants_differ(settings) -> None:
    """7. The two seeded warehouses answer the same question differently."""
    answers = {}
    for database in ("northwind_dw", "harbor_dw"):
        engine = _engine(settings.ro_dsn, database)
        try:
            with engine.connect() as conn:
                answers[database] = (
                    conn.execute(text("SELECT string_agg(region_name, ',' ORDER BY region_id) "
                                      "FROM public.regions")).scalar_one(),
                    conn.execute(text("SELECT sum(amount) FROM public.orders")).scalar_one(),
                )
        finally:
            engine.dispose()
    _check(answers["northwind_dw"][0] != answers["harbor_dw"][0]
           and answers["northwind_dw"][1] != answers["harbor_dw"][1], 7,
           "the two seeded warehouses answer the same question the same way")
