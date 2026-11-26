"""make reindex: rebuild one database's schema registry and index (§13.4).

For a database whose tables changed outside SpeakQL -- a column added by a
migration, a table dropped by hand. It replaces the reindex API route, which
v6.1 removed: rebuilding what the models are shown about a database is an
operator's job, not a button.

    make reindex DB=3                     # by connection id
    make reindex DB=northwind_sales@northwind.co   # by name and company domain

Without make (Windows PowerShell), the same thing:

    docker compose exec -T api python scripts/reindex.py 3

It runs inside the api container, as the API's own roles: the registry is
written as speakql_app, the database is read as speakql_ro.

What it keeps. Introspection replaces the registry wholesale, which would
reset every column to private and reopen every table an owner had marked
read-only. db/reindex.py snapshots both and puts them back.

The index. The API embeds each database's tables once and keeps them, keyed
by the tables' own names and descriptions; a registry that changed no longer
matches the key, so the API rebuilds that database's index on the next
question about it. Nothing has to be restarted.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func, select  # noqa: E402

from api.routes_connections import schemas_for  # noqa: E402
from app.config import load  # noqa: E402
from db.engines import Engines  # noqa: E402
from db.entities import Connection, Organisation  # noqa: E402
from db.reindex import reindex  # noqa: E402
from db.session import SessionFactory  # noqa: E402
from db.tenant_engine import ConnectionUnavailable  # noqa: E402

USAGE = "usage: reindex.py <connection id | name@company-domain>"


def find(session, target: str) -> Connection:
    """A connection by id, or by its name and its organisation's domain.

    Names are unique within an organisation and a domain names at most one
    company, so name@domain names at most one database. A personal
    workspace has no domain: name its database by id.
    """
    target = target.strip()
    if target.isdigit():
        connection = session.get(Connection, int(target))
        if connection is None:
            raise SystemExit(f"reindex: no database has id {target}")
        return connection

    name, at, domain = target.rpartition("@")
    if not at or not name or not domain:
        raise SystemExit(USAGE)
    found = session.scalars(
        select(Connection)
        .join(Organisation, Organisation.id == Connection.org_id)
        .where(Connection.name == name,
               Organisation.kind == "company",
               func.lower(Organisation.domain) == domain.lower())
    ).all()
    if not found:
        raise SystemExit(f"reindex: no database named {name!r} at {domain}")
    if len(found) > 1:
        # Cannot happen while (org, name) and a company's domain are unique;
        # refused rather than guessed if it ever does.
        raise SystemExit(f"reindex: {target} names {len(found)} databases; use an id")
    return found[0]


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(USAGE, file=sys.stderr)
        return 2

    settings = load()
    engines = Engines(settings)
    sessions = SessionFactory(engines.meta)
    try:
        with sessions.begin() as session:
            connection = find(session, argv[0])
            try:
                engine = engines.tenants.read(connection)
                result = reindex(session, engine, connection.id,
                                 only_schemas=schemas_for(connection))
            except ConnectionUnavailable as exc:
                print(f"reindex: {connection.name} cannot be read: {exc}",
                      file=sys.stderr)
                return 1
            print(f"reindexed {connection.name} (id {connection.id}): {result.summary}. "
                  "Public columns and read-only marks were kept; the API "
                  "rebuilds its index on the next question.")
    finally:
        engines.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
