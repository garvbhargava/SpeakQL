"""Read a warehouse's shape into schema_registry (Backend Plan §9.2).

Runs under the read-only role, like everything else on the read path. It asks
the catalogue what tables and columns exist and records one row per column --
which is what retrieval searches, what the validator checks against, and where
the explanation's column names come from.

**Reindex is the last stage of ingestion, not a separate chore.** Until
Revision 5 an uploaded table was not retrievable until somebody remembered to
run a command, which meant the demo had a step that looked like a bug.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import bindparam, delete, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from db.entities import EditableTable, SchemaColumn

log = logging.getLogger("speakql.introspect")

# Never introspected. They are not customer data and the validator refuses
# them anyway; recording them would only put their names in the retriever.
_SKIP_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast", "member_edits")

_COLUMNS_SQL = """
SELECT c.table_schema, c.table_name, c.column_name, c.data_type, c.is_nullable
FROM information_schema.columns c
JOIN information_schema.tables t
  ON t.table_schema = c.table_schema AND t.table_name = c.table_name
WHERE t.table_type = 'BASE TABLE'
  AND c.table_schema NOT IN :skip
  {only}
ORDER BY c.table_schema, c.table_name, c.ordinal_position
"""

# The default editable list: every table with a SINGLE-column primary key.
# A composite key is excluded -- the edit path scopes by one column, and
# pretending otherwise would fail at the worst moment.
#
# Read from pg_catalog, NOT information_schema. The information_schema
# constraint views show a constraint only to a role that owns the table or
# holds some privilege on it OTHER than SELECT -- and this runs as speakql_ro,
# which holds SELECT and nothing else. The first version used them, and on a
# real bootstrap found "0 editable" tables in a warehouse where every table
# has a primary key: the correction workflow had nothing to correct.
_PRIMARY_KEYS_SQL = """
SELECT n.nspname AS table_schema, c.relname AS table_name,
       a.attname AS column_name
FROM pg_constraint con
JOIN pg_class c      ON c.oid = con.conrelid
JOIN pg_namespace n  ON n.oid = c.relnamespace
JOIN pg_attribute a  ON a.attrelid = c.oid AND a.attnum = con.conkey[1]
WHERE con.contype = 'p'
  AND cardinality(con.conkey) = 1
  AND c.relkind = 'r'
  AND n.nspname NOT IN :skip
  {only}
"""


# Single-column foreign keys: the join paths. Same reason as above for reading
# pg_catalog rather than information_schema -- a SELECT-only role sees no
# constraints there.
_FOREIGN_KEYS_SQL = """
SELECT n.nspname AS table_schema, c.relname AS table_name, a.attname AS column_name,
       fn.nspname AS ref_schema, fc.relname AS ref_table, fa.attname AS ref_column
FROM pg_constraint con
JOIN pg_class c       ON c.oid = con.conrelid
JOIN pg_namespace n   ON n.oid = c.relnamespace
JOIN pg_attribute a   ON a.attrelid = c.oid AND a.attnum = con.conkey[1]
JOIN pg_class fc      ON fc.oid = con.confrelid
JOIN pg_namespace fn  ON fn.oid = fc.relnamespace
JOIN pg_attribute fa  ON fa.attrelid = fc.oid AND fa.attnum = con.confkey[1]
WHERE con.contype = 'f'
  AND cardinality(con.conkey) = 1
  AND n.nspname NOT IN :skip
  {only}
"""


def _statement(template: str, column: str, only_schemas):
    """Bind the schema lists as EXPANDING parameters.

    `IN :skip` with a plain tuple binds the tuple as one value, which psycopg 3
    will not expand into a list -- another bug the first version would have hit
    on its first real run.
    """
    only_clause = f"AND {column} IN :only" if only_schemas else ""
    stmt = text(template.format(only=only_clause))
    params = [bindparam("skip", expanding=True)]
    if only_schemas:
        params.append(bindparam("only", expanding=True))
    return stmt.bindparams(*params)


@dataclass
class IntrospectionResult:
    tables: int
    columns: int
    editable: int
    foreign_keys: int = 0

    @property
    def summary(self) -> str:
        return (
            f"{self.tables} tables, {self.columns} columns, "
            f"{self.foreign_keys} foreign keys, {self.editable} editable"
        )


def introspect(meta: Session, engine: Engine, connection_id: int, *,
               only_schemas: tuple[str, ...] | None = None) -> IntrospectionResult:
    """Replace the registry for one connection, in one transaction.

    Replace rather than merge: a column that was dropped upstream must vanish
    from the registry, or the retriever will keep offering it to the generator
    and the generator will keep writing SQL that fails.

    `only_schemas` restricts what is read. It matters for uploaded datasets,
    which live in per-organisation schemas inside a database every
    organisation's uploads share: introspecting the whole database would put
    another organisation's table names into this organisation's registry.
    """
    params: dict = {"skip": list(_SKIP_SCHEMAS)}
    if only_schemas:
        params["only"] = list(only_schemas)

    with engine.connect() as conn:
        columns = conn.execute(
            _statement(_COLUMNS_SQL, "c.table_schema", only_schemas), params
        ).all()
        primary_keys = conn.execute(
            _statement(_PRIMARY_KEYS_SQL, "n.nspname", only_schemas), params
        ).all()
        foreign_keys = conn.execute(
            _statement(_FOREIGN_KEYS_SQL, "n.nspname", only_schemas), params
        ).all()

    references = {
        (schema_name, table_name, column_name): f"{ref_schema}.{ref_table}.{ref_column}"
        for schema_name, table_name, column_name, ref_schema, ref_table, ref_column
        in foreign_keys
    }

    keys = {(schema_name, table_name, column_name)
            for schema_name, table_name, column_name in primary_keys}

    meta.execute(delete(SchemaColumn).where(SchemaColumn.connection_id == connection_id))
    meta.execute(delete(EditableTable).where(EditableTable.connection_id == connection_id))

    tables: set[tuple[str, str]] = set()
    for schema_name, table_name, column_name, data_type, nullable in columns:
        tables.add((schema_name, table_name))
        where = (schema_name, table_name, column_name)
        meta.add(SchemaColumn(
            connection_id=connection_id,
            schema_name=schema_name,
            table_name=table_name,
            column_name=column_name,
            data_type=data_type,
            # Recorded because "no units recorded" means IS NULL, and a model
            # that cannot see which columns are nullable writes units = 0.
            is_nullable=(nullable == "YES"),
            description=_describe(table_name, column_name,
                                  is_key=where in keys,
                                  references_to=references.get(where)),
            # Nothing is public until an owner says so. Defaulting to public
            # would mean a viewer could read a column the day it was added.
            is_public=False,
            references_to=references.get((schema_name, table_name, column_name)),
        ))

    editable = 0
    for schema_name, table_name, pk_column in primary_keys:
        meta.add(EditableTable(
            connection_id=connection_id,
            schema_name=schema_name,
            table_name=table_name,
            pk_column=pk_column,
        ))
        editable += 1

    meta.flush()
    result = IntrospectionResult(len(tables), len(columns), editable,
                                 len(references))
    log.info("introspected connection %s: %s", connection_id, result.summary)
    return result


# Matched against the column's LAST word, its head noun, never as substrings:
# "country" contains "count" and "discount_pct" contains "count" too, and both
# were described as "how many". The head noun is what the column holds:
# total_units holds units, unit_price holds a price.
_MONEY = ("amount", "total", "price", "cost", "revenue", "value", "sales")
_COUNT = ("units", "qty", "quantity", "count")
_PERCENT = ("pct", "percent", "percentage")
# Words that begin with a vowel letter but not a vowel sound, and the reverse.
_SAYS_A = ("uni", "use", "usu", "eu", "one")
_SAYS_AN = ("hour", "honest", "honour", "honor")


def _singular(table_name: str) -> str:
    if table_name.endswith("ies"):
        return table_name[:-3] + "y"
    if table_name.endswith("ss"):
        return table_name
    return table_name[:-1] if table_name.endswith("s") else table_name


def _noun(name: str) -> str:
    """A table or column name as words: purchase_orders -> "purchase order"."""
    return _singular(name).replace("_", " ")


def _a(phrase: str) -> str:
    """The phrase with "a" or "an", by sound rather than by letter."""
    word = phrase.lower()
    if word.startswith(_SAYS_AN):
        return f"an {phrase}"
    if word.startswith(_SAYS_A):
        return f"a {phrase}"
    return f"{'an' if word[:1] in 'aeiou' else 'a'} {phrase}"


def _describe(table_name: str, column_name: str, *, is_key: bool = False,
              references_to: str | None = None) -> str | None:
    """A first-pass description, so retrieval has more than an identifier to
    match against. An owner can replace it, and a real comment on the column
    beats both -- but an empty description helps nobody.

    These are read by the retriever and shown to the generator, so they have
    to be sentences rather than noise: the first version turned `order_date`
    into "when the order order", which is worse than saying nothing.

    What the catalogue knows comes first: a primary key is the table's
    identifier whatever it is called (po_id, ticket_id), and a foreign key
    belongs to the table it references. The name is only a fallback.
    """
    thing = _noun(table_name)
    words = column_name.split("_")
    head = words[-1]

    if is_key:
        return f"identifier of {_a(thing)}"
    if references_to:
        return f"the {_noun(references_to.split('.')[-2])} this {thing} belongs to"
    if column_name.endswith("_id"):
        target = _singular(column_name[:-3])
        if target in (_singular(table_name), table_name):
            return f"identifier of {_a(thing)}"
        return f"the {target.replace('_', ' ')} this {thing} belongs to"
    for suffix in ("_date", "_at", "_on"):
        if column_name.endswith(suffix):
            stem = column_name[: -len(suffix)]
            if stem in (_singular(table_name), table_name):
                return f"the date of the {thing}"
            verb = stem.replace("_", " ")
            # starts_on, ends_on: a verb in the present tense, not "was starts"
            if stem.endswith("s") and not stem.endswith("ss"):
                return f"the date the {thing} {verb}"
            return f"the date the {thing} was {verb}"
    if column_name in ("name", "title", "label"):
        return f"the {column_name} of the {thing}"
    if column_name.endswith("_name") and column_name[:-5] in (
            _singular(table_name), table_name):
        return f"the name of the {thing}"
    if head in _PERCENT and len(words) > 1:
        return f"{' '.join(words[:-1])} of {_a(thing)}, as a percentage"
    if head in _MONEY:
        return f"{' '.join(words)} of {_a(thing)}, in money"
    if head in _COUNT or column_name.startswith(("number_of_", "num_")):
        return f"how many, for {_a(thing)}"
    return f"{' '.join(words)} of {_a(thing)}"
