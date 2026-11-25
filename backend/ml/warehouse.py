"""The seeded warehouse's shape, read from the registry the API itself uses.

Not typed out again here. If the schema and the training data can disagree,
one day they will -- and the symptom is a model that quietly writes SQL for a
table that no longer looks like that.

Read exactly as the API reads it (api/routes_ask.py, _registry_columns): every
column with its description and nullability, in id order. Both models see that
order and those descriptions at serving time, so training has to see the same.
tests/test_retriever_text.py holds the two readers to identical table text.

The registry is also checked against the warehouse it describes before it is
returned. It is written by the bootstrap, so a registry left from before the
warehouse changed -- six tables, where §11.4 now has 18 -- would train both
models on a warehouse that no longer exists. Training stops instead.

ml/ and app/ exchange files only, never imports (§2.3): this module reads the
registry through its own connection and shares nothing with app/. It shares
core/'s Column and table_document, the existing contract with ml/.
"""

from __future__ import annotations

import os

from core.schema_retriever import Column, table_document
from ml.paths import BACKEND

CONNECTION = "northwind_sales"


def _dsn(name: str) -> str:
    dsn = os.environ.get(name, "")
    if not dsn:
        env = BACKEND / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith(f"{name}="):
                    dsn = line.split("=", 1)[1].strip()
    if not dsn:
        raise SystemExit(f"set {name} (the stack must be bootstrapped)")
    return dsn


def registry_columns(connection: str = CONNECTION) -> list[Column]:
    """Every registry column of one connection, in id order, as core's Column."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    engine = create_engine(_dsn("META_DSN"), future=True)
    try:
        with engine.connect() as conn:
            database = conn.execute(text(
                "SELECT database_name FROM connections WHERE name = :name"
            ), {"name": connection}).scalar()
            rows = conn.execute(text(
                "SELECT r.schema_name, r.table_name, r.column_name, r.data_type, "
                "       r.description, r.is_public, r.references_to, r.is_nullable "
                "FROM schema_registry r JOIN connections c ON c.id = r.connection_id "
                "WHERE c.name = :name AND r.schema_name = 'public' ORDER BY r.id"
            ), {"name": connection}).all()
    finally:
        engine.dispose()

    if not rows:
        raise SystemExit(
            f"no registry rows for {connection!r}; run the bootstrap first")

    columns = [
        Column(schema_name=schema_name, table_name=table_name,
               column_name=column_name, data_type=data_type,
               description=description, is_public=is_public,
               references_to=references_to, is_nullable=is_nullable)
        for (schema_name, table_name, column_name, data_type, description,
             is_public, references_to, is_nullable) in rows
    ]
    _matches_the_warehouse(connection, database, columns)
    return columns


def table_documents(columns: list[Column]) -> dict[str, str]:
    """{table: the text Model A embeds for it}, built as the API builds it:
    the table's columns in registry order, each with its description."""
    by_table: dict[str, list[Column]] = {}
    for column in columns:
        by_table.setdefault(column.table_name, []).append(column)
    return {
        table: table_document(table, [c.column_name for c in cols],
                              [c.description for c in cols])
        for table, cols in by_table.items()
    }


def warehouse_schema(connection: str = CONNECTION
                     ) -> tuple[dict[str, list[str]], list[dict]]:
    """({table: [column, ...]}, [foreign key, ...]) for one connection."""
    tables: dict[str, list[str]] = {}
    foreign_keys: list[dict] = []
    for column in registry_columns(connection):
        tables.setdefault(column.table_name, []).append(column.column_name)
        if column.references_to:
            target = column.references_to.split(".")
            foreign_keys.append({
                "table": column.table_name, "column": column.column_name,
                "references_table": target[-2], "references_column": target[-1],
            })
    return tables, foreign_keys


def _matches_the_warehouse(connection: str, database: str | None,
                           columns: list[Column]) -> None:
    """Refuse a registry whose tables and columns differ from the warehouse's.

    Read as speakql_ro, the role every read in the product uses, from the
    catalogue rather than from anything the seed or the registry wrote.
    """
    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    if not database:
        raise SystemExit(f"{connection!r} names no hosted database to check against")

    engine = create_engine(make_url(_dsn("RO_DSN")).set(database=database),
                           future=True)
    try:
        with engine.connect() as conn:
            live = {(table, column) for table, column in conn.execute(text(
                "SELECT c.table_name, c.column_name "
                "FROM information_schema.columns c "
                "JOIN information_schema.tables t "
                "  ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'"))}
    finally:
        engine.dispose()

    registry = {(c.table_name, c.column_name) for c in columns}
    if registry != live:
        missing = sorted(f"{t}.{c}" for t, c in live - registry)
        stale = sorted(f"{t}.{c}" for t, c in registry - live)
        raise SystemExit(
            f"the registry for {connection!r} does not match {database}: "
            f"missing {missing or 'nothing'}, no longer there {stale or 'nothing'}. "
            "Run the bootstrap again so training sees the warehouse as it is.")


if __name__ == "__main__":
    columns = registry_columns()
    documents = table_documents(columns)
    for table, document in documents.items():
        print(document)
    tables, foreign_keys = warehouse_schema()
    print(f"{len(tables)} tables, {len(foreign_keys)} foreign keys; "
          "the registry matches the warehouse")
