"""What an account can write, asked of PostgreSQL itself (§8.3, §9.4).

An external database is registered only with an account that cannot write
(§8.3), and §9.4 assertion 6 asks the same question again of every account
already registered. One function answers it for both, so the check at
registration and the check afterwards can never drift apart.

Checking role_table_grants alone is the mistake: it lists only DIRECT grants,
so a superuser shows none, and neither does an account that inherits write
access through a role it belongs to. has_table_privilege and
has_any_column_privilege resolve inheritance, and the second also sees a write
granted on some columns only -- the way speakql_write itself is granted
(§9.2). The role flags catch the accounts that bypass privileges entirely.
"""

from __future__ import annotations

from sqlalchemy import text

_ELEVATED = text(
    "SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb "
    "FROM pg_roles WHERE rolname = current_user"
)

# Every table outside the system schemas the account can see, and any write
# it holds on one: INSERT, UPDATE, DELETE or TRUNCATE on the table, or INSERT
# or UPDATE on any of its columns.
_WRITABLE_TABLES = text("""
    SELECT t.name FROM (
        SELECT quote_ident(table_schema) || '.' || quote_ident(table_name) AS name
        FROM information_schema.tables
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_type = 'BASE TABLE'
    ) AS t
    WHERE has_table_privilege(current_user, t.name, 'INSERT')
       OR has_table_privilege(current_user, t.name, 'UPDATE')
       OR has_table_privilege(current_user, t.name, 'DELETE')
       OR has_table_privilege(current_user, t.name, 'TRUNCATE')
       OR has_any_column_privilege(current_user, t.name, 'INSERT')
       OR has_any_column_privilege(current_user, t.name, 'UPDATE')
    ORDER BY t.name
""")

# §8.3: a refusal names the offending tables. A long list is cut short here.
_NAMED = 10

# DDL: CREATE on any schema outside the system ones (§8.3).
_CREATABLE_SCHEMAS = text("""
    SELECT count(*) FROM pg_namespace
    WHERE nspname NOT IN ('pg_catalog', 'information_schema')
      AND nspname NOT LIKE 'pg\\_%'
      AND has_schema_privilege(current_user, nspname, 'CREATE')
""")


def account_can_write(conn) -> str | None:
    """Why the connected account could change something, or None when it
    holds no write privilege of any kind (§8.3: no INSERT, UPDATE, DELETE or
    DDL). Read-only queries; safe on a read-only transaction."""
    if conn.execute(_ELEVATED).scalar_one_or_none():
        return "this account is a superuser or can manage roles or databases"
    writable = conn.execute(_WRITABLE_TABLES).scalars().all()
    if writable:
        named = ", ".join(writable[:_NAMED])
        more = len(writable) - _NAMED
        return ("this account can write to " + named
                + (f" and {more} more table{'s' if more != 1 else ''}" if more > 0 else ""))
    creatable = conn.execute(_CREATABLE_SCHEMAS).scalar_one()
    if creatable:
        return (f"this account can create objects in {creatable} "
                f"schema{'s' if creatable != 1 else ''}")
    return None
