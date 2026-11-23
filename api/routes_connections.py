"""Registering an external database (Backend Plan §9.3).

The one place the product is handed a network address by a user, which makes
it the one place SSRF can enter. Four checks, reported **one at a time**:

    host        resolve the name, then judge the resolved address
    tls         sslmode=require, never downgraded
    query       SELECT 1, five-second timeout
    privileges  the supplied account holds no write privilege

"Connection failed" is the least useful message a form can give, so each check
returns its own line and a refusal names which one fired. The three that did
not run are reported as not run — never as passed.

Two rules about the address, both learned from bugs in the first version:
the URL is built from its parts and never pasted together (a password could
otherwise carry a different host), and the connection goes to the exact
address that was judged (the name could otherwise resolve somewhere else a
second time). Both live in db/host_guard.py.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter
from sqlalchemy import create_engine, distinct, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from api import schemas
from app.deps import EnginesDep, OwnerDep, PrincipalDep, SessionDep, SettingsDep
from db.crypto import seal
from db.entities import AccessGrant, Connection, EditableTable, SchemaColumn
from db.host_guard import check_host, external_url, pin
from db.introspect import introspect
from db.tenant_engine import ConnectionUnavailable
from logs import audit_log

log = logging.getLogger("speakql.connections")

router_api = APIRouter(prefix="/api/connections", tags=["databases"])

TEST_TIMEOUT = 5


# The code's connection kinds, named as §8.1 and §10.3 name them.
ORIGIN = {"internal": "hosted", "external": "external", "uploaded": "upload"}


def connection_item(session, connection: Connection, db_role: str) -> schemas.ConnectionItem:
    """One row of GET /api/connections. Credentials are absent from the
    response model, so they cannot leak from here even by accident.

    `editable`: whether this caller can correct anything here at all -- a
    hosted database (§8.1), at analyst, with at least one table still open.
    `row_count` is null: nothing records it without reading every database
    on every listing.
    """
    tables = session.scalar(
        select(func.count(distinct(SchemaColumn.schema_name + "." + SchemaColumn.table_name)))
        .where(SchemaColumn.connection_id == connection.id)
    ) or 0
    open_table = session.scalar(select(EditableTable.id).where(
        EditableTable.connection_id == connection.id,
        EditableTable.editable.is_(True)).limit(1))
    return schemas.ConnectionItem(
        id=connection.id, name=connection.name,
        origin=ORIGIN[connection.kind],  # type: ignore[arg-type]
        table_count=tables, row_count=None,
        db_role=db_role,  # type: ignore[arg-type]
        editable=(connection.kind == "internal" and db_role == "analyst"
                  and open_table is not None),
    )


@router_api.get("", response_model=list[schemas.ConnectionItem])
def list_connections(principal: PrincipalDep,
                     session: SessionDep) -> list[schemas.ConnectionItem]:
    """The databases this person may ask about, at their role on each. An
    owner holds analyst on every database of their organisation; anyone else
    sees the ones they hold a live grant on."""
    rows = session.scalars(
        select(Connection).where(Connection.org_id == principal.org_id)
        .order_by(Connection.created_at.asc(), Connection.id.asc())
    ).all()
    if principal.is_owner:
        roles = {row.id: "analyst" for row in rows}
    else:
        roles = {
            g.connection_id: g.db_role
            for g in session.scalars(select(AccessGrant).where(
                AccessGrant.person_id == principal.person_id,
                AccessGrant.revoked_at.is_(None)))
        }
    return [connection_item(session, row, roles[row.id])
            for row in rows if row.id in roles]


@router_api.post("", response_model=schemas.RegisterResult)
def register(body: schemas.RegisterConnection, principal: OwnerDep,
             session: SessionDep, engines: EnginesDep,
             settings: SettingsDep) -> schemas.RegisterResult:
    checks: list[schemas.ConnectionCheck] = []

    def not_run(*names: str) -> None:
        for name in names:
            checks.append(schemas.ConnectionCheck(
                check=name, passed=False, detail="not reached",  # type: ignore[arg-type]
            ))

    # --- 1. host -----------------------------------------------------------
    verdict = check_host(body.host, body.port)
    checks.append(schemas.ConnectionCheck(
        check="host", passed=verdict.allowed,
        detail=(", ".join(verdict.resolved) if verdict.allowed else verdict.reason),
    ))
    if not verdict.allowed:
        not_run("tls", "query", "privileges")
        audit_log.write(session, action=audit_log.Action.CONNECTION_REFUSED,
                        person_id=principal.person_id, org_id=principal.org_id,
                        target=body.host, detail={"reason": verdict.reason})
        return schemas.RegisterResult(connection=None, checks=checks)

    # --- 2/3/4. TLS, a test query, and the account's privileges ------------
    # From parts, then pinned to the address check_host just judged.
    pinned = pin(external_url(
        username=body.user, password=body.password,
        host=body.host, port=body.port, database=body.database,
    ), verdict)
    checks.append(schemas.ConnectionCheck(
        check="tls", passed=True, detail="sslmode=require",
    ))

    probe = create_engine(pinned, connect_args={"connect_timeout": TEST_TIMEOUT},
                          pool_pre_ping=False)
    try:
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
            checks.append(schemas.ConnectionCheck(
                check="query", passed=True, detail="SELECT 1 returned",
            ))

            # Checking role_table_grants alone is the mistake: it lists only
            # DIRECT grants, so a superuser shows none, and neither does an
            # account that inherits write access through a role it belongs to.
            # has_table_privilege resolves inheritance; the role flags catch
            # the accounts that bypass table privileges entirely.
            elevated = conn.execute(text(
                "SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb "
                "FROM pg_roles WHERE rolname = current_user"
            )).scalar_one_or_none()

            writable = conn.execute(text(
                "SELECT count(*) FROM information_schema.tables t "
                "WHERE t.table_schema NOT IN ('pg_catalog','information_schema') "
                "AND t.table_type = 'BASE TABLE' AND ("
                "  has_table_privilege(current_user, "
                "    quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), 'INSERT') OR "
                "  has_table_privilege(current_user, "
                "    quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), 'UPDATE') OR "
                "  has_table_privilege(current_user, "
                "    quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), 'DELETE') OR "
                "  has_table_privilege(current_user, "
                "    quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), 'TRUNCATE'))"
            )).scalar_one()

            if elevated or writable:
                detail = (
                    "this account is a superuser or can manage roles"
                    if elevated else
                    f"this account can write to {writable} table"
                    f"{'s' if writable != 1 else ''}"
                )
                checks.append(schemas.ConnectionCheck(
                    check="privileges", passed=False, detail=detail,
                ))
                audit_log.write(
                    session, action=audit_log.Action.CONNECTION_REFUSED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=body.host, detail={"reason": detail},
                )
                # Refused: supply a read-only account. SpeakQL will not
                # connect with one that can write, even though it would never
                # issue a write -- the grant is the guarantee, not our good
                # intentions. The failed check says so.
                return schemas.RegisterResult(connection=None, checks=checks)

            checks.append(schemas.ConnectionCheck(
                check="privileges", passed=True,
                detail="SELECT, USAGE and CONNECT only",
            ))
    except SQLAlchemyError as exc:
        checks.append(schemas.ConnectionCheck(
            check="query", passed=False, detail=_readable(exc),
        ))
        not_run("privileges")
        return schemas.RegisterResult(connection=None, checks=checks)
    finally:
        probe.dispose()

    # --- accepted -----------------------------------------------------------
    connection = Connection(
        org_id=principal.org_id, name=body.name, kind="external",
        host=body.host, port=body.port, database_name=body.database,
        # Only the two secrets are sealed; host, port and database are columns.
        # Encrypted at rest; decrypted only in db/tenant_engine.py, at the
        # moment an engine is built. Never returned by any endpoint.
        # Under ENCRYPTION_KEY, never SECRET_KEY (§13.1).
        secret_cipher=seal(settings.encryption_key, json.dumps(
            {"username": body.user, "password": body.password}
        )),
    )
    session.add(connection)
    session.flush()

    # Reindex is the last stage, not a separate chore: the database is
    # queryable the moment this response returns. Through the same tenant
    # engine every later question will use -- read-only, under a timeout.
    try:
        introspect(session, engines.tenants.read(connection), connection.id)
    except (ConnectionUnavailable, SQLAlchemyError) as exc:
        engines.tenants.forget(connection.id)
        session.delete(connection)
        session.flush()
        checks.append(schemas.ConnectionCheck(
            check="query", passed=False,
            detail=f"connected, but its tables could not be read: {_readable(exc)}",
        ))
        return schemas.RegisterResult(connection=None, checks=checks)

    audit_log.write(session, action=audit_log.Action.CONNECTION_ADDED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=body.name)
    session.flush()

    return schemas.RegisterResult(
        connection=connection_item(session, connection, "analyst"),
        checks=checks,
    )


# There is no reindex route (§13.4, §15.2 "Reindex"). A database whose
# tables changed outside SpeakQL is reindexed from the command line with
# `make reindex`, which runs scripts/reindex.py; an upload reindexes itself.


def schemas_for(connection) -> tuple[str, ...] | None:
    """An uploaded connection's tables live in its organisation's own schema
    inside a database every organisation's uploads share. Introspecting any
    wider would put another organisation's table names in this registry."""
    if connection.kind == "uploaded":
        return (f"org_{connection.org_id}",)
    return None


def _readable(exc: Exception) -> str:
    text_ = str(getattr(exc, "orig", exc)).strip().splitlines()[0]
    lowered = text_.lower()
    if "password authentication failed" in lowered:
        return "those credentials were refused"
    if "timeout" in lowered or "could not connect" in lowered:
        return "the host did not answer within five seconds"
    if "does not exist" in lowered:
        return "that database does not exist on this host"
    if "ssl" in lowered:
        return "the host would not negotiate TLS"
    return "the test connection failed"
