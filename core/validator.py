"""Layer 2: the AST validator (Backend Plan §6, §8).

**This file and edit_validator.py are the only places safety rules live.**
A check anywhere else is a bug, not a second layer.

The rule the whole product rests on:

    Nothing that is not a single read-only SELECT over tables this person is
    allowed to read ever reaches the database.

It is decided by parsing, never by matching text. A blocklist of words is
defeated by `SELECT ... ; DROP`, by comments, by casing, by unicode
lookalikes, and by a hundred things nobody thought of. A parser is defeated by
none of them, because it does not look at the words -- it looks at what the
statement *is*.

The model is never consulted here. The same decision is reached whether the
SQL came from CodeT5, from Gemma, or from a person typing it by hand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

DIALECT = "postgres"


class Refusal(str, Enum):
    """Why a statement was refused. The interface names the rule that fired,
    so these strings are user-facing and must stay readable."""

    UNPARSEABLE = "the statement could not be parsed"
    NOT_SINGLE = "more than one statement was supplied"
    NOT_SELECT = "the statement is not a SELECT"
    WRITE_OPERATION = "the statement writes, and this path only reads"
    DDL = "the statement changes the schema"
    UNKNOWN_TABLE = "the statement names a table that is not in this organisation"
    UNKNOWN_COLUMN = "the statement names a column that is not in this organisation"
    FORBIDDEN_TABLE = "the statement names a table this person may not read"
    FORBIDDEN_COLUMN = "the statement names a column this person may not read"
    SYSTEM_CATALOGUE = "the statement reads a system catalogue"
    NO_TABLES = "the statement names no table at all"
    SUBQUERY_DEPTH = "the statement nests deeper than the limit"
    CARTESIAN = "the statement joins without a condition"
    FUNCTION_NOT_ALLOWED = "the statement calls a function that is not permitted"


# Statement types that write. sqlglot gives us the node type directly, so this
# is a structural check and not a word list.
_WRITE_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge,
)
_DDL_NODES = (
    exp.Create, exp.Drop, exp.Alter, exp.TruncateTable,
)

# Schemas that are never readable, whatever the grant says.
_SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast"}

# Functions that read the filesystem, run commands, or leak the server's
# identity. Aggregates and ordinary scalar functions are allowed; these are
# the ones with side effects or privilege implications.
_FORBIDDEN_FUNCTIONS = {
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "lo_import", "lo_export", "dblink", "dblink_exec", "pg_sleep",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
    "current_setting", "set_config", "query_to_xml", "pg_logdir_ls",
}

MAX_SUBQUERY_DEPTH = 5


@dataclass
class Verdict:
    """The outcome. `allowed` is the only thing callers should branch on."""

    allowed: bool
    refusal: Refusal | None = None
    # Internal only: may quote part of the statement (a parse error does).
    # It goes to query_log, never to a client.
    detail: str = ""
    tables: tuple[str, ...] = ()
    normalised_sql: str = ""
    notes: list[str] = field(default_factory=list)
    # What KIND of statement was refused -- "DELETE", "DROP" -- read from the
    # parsed tree (§10.6, v6.1). It names what was refused without showing
    # the statement. None when nothing could be parsed.
    statement_kind: str | None = None

    @property
    def reason(self) -> str:
        if self.allowed:
            return "accepted"
        base = self.refusal.value if self.refusal else "refused"
        return f"{base}{': ' + self.detail if self.detail else ''}"


@dataclass(frozen=True)
class Permitted:
    """What this caller may read, resolved before validation ever runs.

    `tables` is fully qualified, lowercased `schema.table`.
    `public_only` is True for a viewer grant: they may read only the columns
    marked is_public in the schema registry, given in `public_columns` as
    lowercased `schema.table.column`. Checking them needs `columns`.
    `columns` is every registry column of those tables, as lowercased
    `schema.table.column`. When it is given, every column the statement
    names must be one of them (§6.1); None leaves columns unchecked.
    """

    tables: frozenset[str]
    public_columns: frozenset[str] = frozenset()
    public_only: bool = False
    columns: frozenset[str] | None = None


def _qualified(table: exp.Table) -> str:
    schema = (table.text("db") or "public").lower()
    name = (table.name or "").lower()
    return f"{schema}.{name}"


def validate(sql: str, permitted: Permitted) -> Verdict:
    """Decide whether this statement may run. Never raises."""
    if not sql or not sql.strip():
        return Verdict(False, Refusal.UNPARSEABLE, "the statement is empty")

    # --- one statement, and one only ---------------------------------------
    # Parsing the whole string is what catches `SELECT 1; DROP TABLE x`.
    # A validator that parsed only the first statement would pass it.
    try:
        statements = sqlglot.parse(sql, read=DIALECT)
    except Exception as exc:  # sqlglot raises several types
        return Verdict(False, Refusal.UNPARSEABLE, str(exc).splitlines()[0][:200])

    statements = [s for s in statements if s is not None]
    if not statements:
        return Verdict(False, Refusal.UNPARSEABLE, "nothing to run")
    if len(statements) > 1:
        return Verdict(
            False, Refusal.NOT_SINGLE,
            f"{len(statements)} statements were supplied; only one may run",
            statement_kind=" + ".join(statement_kind(t) for t in statements),
        )

    tree = statements[0]
    kind = statement_kind(tree)

    # --- what KIND of statement is this ------------------------------------
    if isinstance(tree, _DDL_NODES):
        return Verdict(False, Refusal.DDL, type(tree).__name__.upper(),
                       statement_kind=kind)
    if isinstance(tree, _WRITE_NODES):
        return Verdict(False, Refusal.WRITE_OPERATION, type(tree).__name__.upper(),
                       statement_kind=kind)

    # A CTE wrapping a write (`WITH x AS (DELETE ... RETURNING *) SELECT ...`)
    # is a SELECT at the top and a write underneath. Look inside. What was
    # refused is the write, so that is the kind reported.
    for node in tree.find_all(*_WRITE_NODES):
        return Verdict(
            False, Refusal.WRITE_OPERATION,
            f"a {type(node).__name__.upper()} is nested inside the statement",
            statement_kind=statement_kind(node),
        )
    for node in tree.find_all(*_DDL_NODES):
        return Verdict(
            False, Refusal.DDL,
            f"a {type(node).__name__.upper()} is nested inside the statement",
            statement_kind=statement_kind(node),
        )

    if not isinstance(tree, (exp.Select, exp.Union, exp.Subquery)):
        return Verdict(False, Refusal.NOT_SELECT, type(tree).__name__.upper(),
                       statement_kind=kind)

    # SELECT ... INTO creates a table. It parses as a Select.
    if tree.args.get("into"):
        return Verdict(False, Refusal.DDL, "SELECT ... INTO creates a table",
                       statement_kind="SELECT INTO")
    # FOR UPDATE takes row locks, which is a write intention.
    if tree.args.get("locks"):
        return Verdict(False, Refusal.WRITE_OPERATION, "row locking is not permitted",
                       statement_kind="SELECT FOR UPDATE")

    # --- functions ---------------------------------------------------------
    for fn in tree.find_all(exp.Anonymous):
        name = (fn.this or "").lower() if isinstance(fn.this, str) else ""
        if name in _FORBIDDEN_FUNCTIONS:
            return Verdict(False, Refusal.FUNCTION_NOT_ALLOWED, name,
                           statement_kind=kind)
    for fn in tree.find_all(exp.Func):
        name = (fn.sql_name() or "").lower()
        if name in _FORBIDDEN_FUNCTIONS:
            return Verdict(False, Refusal.FUNCTION_NOT_ALLOWED, name,
                           statement_kind=kind)

    # --- which tables ------------------------------------------------------
    # CTE names are not real tables; collect them so they are not demanded of
    # the registry.
    cte_names = {
        (cte.alias_or_name or "").lower()
        for cte in tree.find_all(exp.CTE)
    }

    referenced: set[str] = set()
    for table in tree.find_all(exp.Table):
        bare = (table.name or "").lower()
        if not bare or bare in cte_names:
            continue
        schema = (table.text("db") or "").lower()
        if schema in _SYSTEM_SCHEMAS:
            return Verdict(False, Refusal.SYSTEM_CATALOGUE, f"{schema}.{bare}",
                           statement_kind=kind)
        if bare.startswith("pg_"):
            return Verdict(False, Refusal.SYSTEM_CATALOGUE, bare,
                           statement_kind=kind)
        referenced.add(_qualified(table))

    if not referenced:
        return Verdict(False, Refusal.NO_TABLES, "no table is named",
                       statement_kind=kind)

    # This is the check that stops one company reading another's data. It is
    # the same refusal whether the table belongs to another tenant or does not
    # exist at all, so existence cannot be discovered by iterating (§6.1).
    unknown = sorted(referenced - permitted.tables)
    if unknown:
        return Verdict(
            False, Refusal.UNKNOWN_TABLE, ", ".join(unknown), tuple(sorted(referenced)),
            statement_kind=kind,
        )

    # --- every column exists (§6.1) ----------------------------------------
    # Each column is resolved to the table it comes from -- through aliases,
    # CTEs, subqueries and stars -- against the registry. A column no table
    # holds is refused here instead of failing in the database, and it gets
    # the same wording as an unknown table, for the same reason.
    resolved: exp.Expression | None = None
    if permitted.columns is not None:
        resolved, missing = _resolve_columns(tree, permitted.columns)
        if missing:
            return Verdict(
                False, Refusal.UNKNOWN_COLUMN, missing, tuple(sorted(referenced)),
                statement_kind=kind,
            )

    # --- viewer: public columns only ---------------------------------------
    if permitted.public_only:
        # COUNT(*) counts rows and reads no column, so it is allowed; any
        # other star -- SELECT *, p.* -- must name its columns instead.
        if any(not isinstance(star.parent, exp.Count) for star in tree.find_all(exp.Star)):
            return Verdict(
                False, Refusal.FORBIDDEN_COLUMN,
                "SELECT * is not available on a viewer grant; name the columns",
                tuple(sorted(referenced)), statement_kind=kind,
            )
        # Each column is checked against the table it actually comes from:
        # public is a property of `table.column`, not of a name. Without the
        # registry the source cannot be known, so the answer is no.
        private = ("the registry's columns were not given, so the source of "
                   "each column cannot be checked" if resolved is None
                   else _private_column(resolved, permitted.public_columns))
        if private:
            return Verdict(
                False, Refusal.FORBIDDEN_COLUMN, private, tuple(sorted(referenced)),
                statement_kind=kind,
            )

    # --- shape -------------------------------------------------------------
    depth = _max_depth(tree)
    if depth > MAX_SUBQUERY_DEPTH:
        return Verdict(
            False, Refusal.SUBQUERY_DEPTH,
            f"nested {depth} deep, limit is {MAX_SUBQUERY_DEPTH}",
            tuple(sorted(referenced)), statement_kind=kind,
        )

    notes: list[str] = []
    if _has_cartesian_join(tree):
        # Not refused -- a deliberate cross join is legitimate -- but the
        # answer carries a warning, because it is usually a generation bug.
        notes.append("joins without a condition; the row count may be a product")

    return Verdict(
        allowed=True,
        tables=tuple(sorted(referenced)),
        normalised_sql=tree.sql(dialect=DIALECT),
        notes=notes,
        statement_kind=kind,
    )


def _resolve_columns(tree: exp.Expression,
                     columns: frozenset[str]) -> tuple[exp.Expression | None, str]:
    """The statement with every column tied to the table it comes from, and
    "" -- or None and why a column could not be resolved against the
    registry. Anything that cannot be checked counts as unresolved: this
    fails closed."""
    schema: dict[str, dict[str, dict[str, str]]] = {}
    for qualified in columns:
        schema_name, table, column = qualified.split(".", 2)
        schema.setdefault(schema_name, {}).setdefault(table, {})[column] = "TEXT"
    try:
        resolved = qualify(tree.copy(), schema=schema, dialect=DIALECT,
                           validate_qualify_columns=True, quote_identifiers=False,
                           identify=False, infer_schema=False)
    except Exception as exc:  # noqa: BLE001 - sqlglot raises several types
        return None, str(exc).splitlines()[0][:200] or type(exc).__name__
    return resolved, ""


def _private_column(resolved: exp.Expression, public: frozenset[str]) -> str:
    """The first column read from a real table where it is not public, as
    `schema.table.column`, or "". A column read from a CTE or a subquery is
    checked where that CTE or subquery reads it, in its own scope."""
    for scope in traverse_scope(resolved):
        own_aliases = {select.alias_or_name.lower()
                       for select in getattr(scope.expression, "selects", [])}
        for column in scope.columns:
            name = (column.name or "").lower()
            if not column.table:
                if name in own_aliases:
                    continue        # ORDER BY an output name of this SELECT
                return name or "an unnamed column"
            source = _source_of(scope, column.table)
            if isinstance(source, exp.Table):
                qualified = f"{_qualified(source)}.{name}"
                if qualified not in public:
                    return qualified
            elif source is None:
                return f"{column.table}.{name}"
    return ""


def _source_of(scope, alias: str):
    """What an alias names, looking outward: a correlated subquery reads the
    tables of the query around it."""
    while scope is not None:
        if alias in scope.sources:
            return scope.sources[alias]
        scope = scope.parent
    return None


_KIND_NAMES = {
    exp.Insert: "INSERT", exp.Update: "UPDATE", exp.Delete: "DELETE",
    exp.Merge: "MERGE", exp.Create: "CREATE", exp.Drop: "DROP",
    exp.Alter: "ALTER", exp.TruncateTable: "TRUNCATE",
    exp.Select: "SELECT", exp.Union: "SELECT", exp.Subquery: "SELECT",
}


def statement_kind(node: exp.Expression) -> str:
    """The statement's kind as a person would name it: DELETE, DROP, SELECT.
    Never any of its text."""
    for cls, name in _KIND_NAMES.items():
        if isinstance(node, cls):
            return name
    return type(node).__name__.upper()


def _max_depth(tree: exp.Expression, depth: int = 0) -> int:
    best = depth
    for sub in tree.find_all(exp.Subquery, exp.Select):
        if sub is tree:
            continue
        best = max(best, _max_depth(sub, depth + 1))
        if best > MAX_SUBQUERY_DEPTH * 2:  # stop early; it is already refused
            return best
    return best


def _has_cartesian_join(tree: exp.Expression) -> bool:
    for join in tree.find_all(exp.Join):
        if join.args.get("on") or join.args.get("using"):
            continue
        if (join.side or "").upper() or (join.kind or "").upper() == "CROSS":
            continue
        return True
    return False


def enforce_limit(sql: str, max_rows: int) -> str:
    """Add or tighten a LIMIT. Runs after validation, never instead of it.

    The row cap is a resource guard, not a safety layer: an unbounded SELECT
    on a large table is a slow answer and a large response, not a dangerous
    one. Kept here because it is a statement rewrite and the validator is the
    only module allowed to rewrite statements.
    """
    try:
        tree = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return sql

    existing = tree.args.get("limit")
    if existing is not None:
        try:
            current = int(existing.expression.name)
            if current <= max_rows:
                return tree.sql(dialect=DIALECT)
        except (AttributeError, ValueError):
            pass

    return tree.limit(max_rows).sql(dialect=DIALECT)


# ----------------------------------------------------- incomplete answers ----

_NULL_SKIPPING = (exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Count)


def null_companion(sql: str) -> tuple[str, str] | None:
    """For an answer that aggregates one column, the statement that counts
    the rows the aggregate skipped because that column was NULL (§4.4
    "Incomplete", §10.6 `incomplete`).

    SUM, AVG, MIN, MAX and COUNT(column) pass over NULLs silently, so a total
    over rows with gaps is short with nothing to say so. The companion keeps
    the statement's FROM, JOINs and WHERE, drops grouping, ordering and
    limits, and counts the rows where the aggregated column IS NULL.

    Returns (companion SQL, "table.column"), or None when the answer is not
    a single aggregate over a plain column. A rewrite, not a safety rule: the
    caller validates the companion with validate() before it runs, exactly
    like any other statement.
    """
    try:
        tree = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return None
    if not isinstance(tree, exp.Select):
        return None

    aggregates = [
        node for projection in tree.expressions
        for node in projection.find_all(*_NULL_SKIPPING)
    ]
    if len(aggregates) != 1:
        return None
    target = aggregates[0].this
    if isinstance(target, exp.Distinct):
        target = target.expressions[0] if len(target.expressions) == 1 else None
    if not isinstance(target, exp.Column) or not target.name:
        return None   # COUNT(*), or an expression rather than a column

    column = target.copy()
    companion = tree.copy()
    for arg in ("group", "having", "order", "limit", "offset", "distinct",
                "qualify", "windows"):
        companion.set(arg, None)
    companion.set("expressions", [
        exp.alias_(exp.Count(this=exp.Star()), "excluded_rows")])
    companion = companion.where(exp.Is(this=column, expression=exp.Null()))

    return companion.sql(dialect=DIALECT), _column_label(tree, target)


def null_rows(sql: str, columns: list[str], key: str | None, limit: int) -> str | None:
    """The rows behind null_companion's count, themselves (§4.4 "cells to
    fill", §7.1; D10, gap 1): the statement's FROM, JOINs and WHERE, the
    aggregated column IS NULL, and `columns` of the table that column belongs
    to, in `key` order, at most `limit` of them.

    None when the answer is not a single aggregate over a plain column, or
    when the column's table cannot be told apart. A rewrite, not a safety
    rule: the caller validates it with validate() before it runs.
    """
    try:
        tree = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return None
    if not isinstance(tree, exp.Select) or not columns:
        return None
    aggregates = [
        node for projection in tree.expressions
        for node in projection.find_all(*_NULL_SKIPPING)
    ]
    if len(aggregates) != 1:
        return None
    target = aggregates[0].this
    if isinstance(target, exp.Distinct):
        target = target.expressions[0] if len(target.expressions) == 1 else None
    if not isinstance(target, exp.Column) or not target.name:
        return None

    qualifier = target.table or ""
    if not qualifier:
        tables = list(tree.find_all(exp.Table))
        if len(tables) != 1:
            return None
        qualifier = tables[0].alias_or_name

    rows = tree.copy()
    for arg in ("group", "having", "order", "limit", "offset", "distinct",
                "qualify", "windows"):
        rows.set(arg, None)
    # Column names from the registry are quoted (a column may be a reserved
    # word); the qualifier is written as the statement wrote it, so Postgres
    # folds both the same way.
    def named(column: str) -> exp.Column:
        return exp.Column(this=exp.to_identifier(column, quoted=True),
                          table=exp.to_identifier(qualifier))

    rows.set("expressions", [named(name) for name in columns])
    rows = rows.where(exp.Is(this=target.copy(), expression=exp.Null()))
    if key:
        rows = rows.order_by(named(key))
    return rows.limit(limit).sql(dialect=DIALECT)


def _column_label(tree: exp.Select, column: exp.Column) -> str:
    """"orders.amount" for o.amount, resolving the alias to the real table."""
    aliases: dict[str, str] = {}
    tables = [t for t in tree.find_all(exp.Table)]
    for table in tables:
        aliases[(table.alias_or_name or "").lower()] = (table.name or "").lower()
    qualifier = (column.table or "").lower()
    if qualifier:
        return f"{aliases.get(qualifier, qualifier)}.{column.name}"
    if len(tables) == 1:
        return f"{(tables[0].name or '').lower()}.{column.name}"
    return column.name
