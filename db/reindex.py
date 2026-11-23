"""Reindex a connection without losing what its owner decided (§13.4).

db/introspect.py replaces a connection's registry wholesale -- the right
thing for what the database itself says (a dropped column must vanish), and
the wrong thing for what an owner said about it. Two of those live in the
registry:

    schema_registry.is_public     which columns a viewer may read
    editable_tables.editable      a table the owner marked read-only, and who

Introspection resets both: every column private, every table with a key
editable. Run bare after an owner had set them, it would leave every viewer
with nothing to read and quietly reopen tables the owner had closed. So
every reindex goes through here: snapshot, introspect, restore, keyed by
schema, table and column. A column or table that no longer exists simply has
nothing to restore to.

Used by `make reindex` (scripts/reindex.py), and by the upload route, whose
new table is introspected into a connection that may already hold others.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from db.entities import EditableTable, SchemaColumn
from db.introspect import IntrospectionResult, introspect


def reindex(meta: Session, engine: Engine, connection_id: int, *,
            only_schemas: tuple[str, ...] | None = None) -> IntrospectionResult:
    public = {
        (r.schema_name, r.table_name, r.column_name)
        for r in meta.scalars(select(SchemaColumn).where(
            SchemaColumn.connection_id == connection_id,
            SchemaColumn.is_public.is_(True)))
    }
    marks = {
        (r.schema_name, r.table_name): r.marked_by
        for r in meta.scalars(select(EditableTable).where(
            EditableTable.connection_id == connection_id,
            EditableTable.editable.is_(False)))
    }

    result = introspect(meta, engine, connection_id, only_schemas=only_schemas)

    for row in meta.scalars(select(SchemaColumn).where(
            SchemaColumn.connection_id == connection_id)):
        if (row.schema_name, row.table_name, row.column_name) in public:
            row.is_public = True
    for row in meta.scalars(select(EditableTable).where(
            EditableTable.connection_id == connection_id)):
        key = (row.schema_name, row.table_name)
        if key in marks:
            row.editable = False
            row.marked_by = marks[key]
    meta.flush()
    return result
