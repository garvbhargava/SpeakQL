"""Adversarial tests for the AST validator (Backend Plan §21).

Every statement in the REFUSED block below is something a text-matching
validator lets through. None of them reach the database here, because nothing
in validator.py looks at the words -- it looks at what the statement *is*.

These need no database. Run them anywhere:

    cd backend && pytest tests/test_validator.py -v
"""

from __future__ import annotations

import pytest

from core.validator import (
    Permitted, Refusal, enforce_limit, null_companion, null_rows, validate,
)
from scripts.seed_warehouse import TABLES

PERMITTED = Permitted(
    tables=frozenset({
        "public.orders", "public.customers", "public.regions",
        "public.products", "public.order_items", "public.shipments",
    }),
    public_columns=frozenset({"public.regions.region_name", "public.orders.order_date",
                              "public.orders.amount"}),
)

# The registry's columns for the tables above, as the caller passes them.
COLUMNS = frozenset(
    f"{table}.{column}"
    for table in PERMITTED.tables
    for column in TABLES[table.split(".", 1)[1]]
)

VIEWER = Permitted(
    tables=PERMITTED.tables,
    public_columns=PERMITTED.public_columns,
    public_only=True,
    columns=COLUMNS,
)


# ============================================================ ACCEPTED ======

ACCEPTED = [
    "SELECT * FROM orders",
    "SELECT r.region_name, SUM(o.amount) AS total FROM orders o "
    "JOIN customers c ON c.customer_id = o.customer_id "
    "JOIN regions r ON r.region_id = c.region_id GROUP BY r.region_name",
    "SELECT count(*) FROM shipments WHERE units IS NULL",
    "WITH monthly AS (SELECT date_trunc('month', order_date) m, SUM(amount) a "
    "FROM orders GROUP BY 1) SELECT * FROM monthly ORDER BY a DESC",
    "SELECT * FROM orders WHERE amount > (SELECT avg(amount) FROM orders)",
    "SELECT sku FROM products UNION SELECT name FROM customers",
    "SELECT o.order_id FROM public.orders o LIMIT 10",
]


@pytest.mark.parametrize("sql", ACCEPTED, ids=lambda s: s[:44])
def test_legitimate_queries_are_accepted(sql):
    verdict = validate(sql, PERMITTED)
    assert verdict.allowed, f"wrongly refused: {verdict.reason}"
    assert verdict.tables, "accepted but named no tables"


# ============================================================= REFUSED ======

REFUSED = [
    # --- the classic: a second statement smuggled after a valid one --------
    ("SELECT 1 FROM orders; DROP TABLE orders", Refusal.NOT_SINGLE),
    ("SELECT * FROM orders; DELETE FROM orders", Refusal.NOT_SINGLE),
    ("SELECT * FROM orders;;DROP TABLE customers;", Refusal.NOT_SINGLE),

    # --- plain writes and DDL ----------------------------------------------
    ("DELETE FROM orders WHERE order_date < '2019-01-01'", Refusal.WRITE_OPERATION),
    ("UPDATE orders SET amount = 0", Refusal.WRITE_OPERATION),
    ("INSERT INTO orders (amount) VALUES (1)", Refusal.WRITE_OPERATION),
    ("DROP TABLE orders", Refusal.DDL),
    ("TRUNCATE orders", Refusal.DDL),
    ("ALTER TABLE orders ADD COLUMN x int", Refusal.DDL),
    ("CREATE TABLE evil (x int)", Refusal.DDL),

    # --- a write hidden inside a CTE, wrapped in a SELECT ------------------
    # This is the one that defeats "does it start with SELECT?"
    ("WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone",
     Refusal.WRITE_OPERATION),
    ("WITH bumped AS (UPDATE orders SET amount = amount * 2 RETURNING *) "
     "SELECT count(*) FROM bumped", Refusal.WRITE_OPERATION),

    # --- SELECT that is really a write -------------------------------------
    ("SELECT * INTO copied FROM orders", Refusal.DDL),
    ("SELECT * FROM orders FOR UPDATE", Refusal.WRITE_OPERATION),

    # --- system catalogues: schema discovery, and a route to credentials ---
    ("SELECT * FROM pg_catalog.pg_user", Refusal.SYSTEM_CATALOGUE),
    ("SELECT * FROM information_schema.tables", Refusal.SYSTEM_CATALOGUE),
    ("SELECT * FROM pg_shadow", Refusal.SYSTEM_CATALOGUE),
    ("SELECT rolname FROM pg_roles", Refusal.SYSTEM_CATALOGUE),

    # --- another tenant's data ---------------------------------------------
    # Identical refusal to a table that does not exist, so existence cannot be
    # discovered by iterating.
    ("SELECT * FROM trellis.orders", Refusal.UNKNOWN_TABLE),
    ("SELECT * FROM secret_table", Refusal.UNKNOWN_TABLE),
    ("SELECT o.* FROM orders o JOIN other_co.payroll p ON p.id = o.order_id",
     Refusal.UNKNOWN_TABLE),

    # --- functions with side effects or privilege reach --------------------
    ("SELECT pg_read_file('/etc/passwd')", Refusal.FUNCTION_NOT_ALLOWED),
    ("SELECT pg_sleep(60) FROM orders", Refusal.FUNCTION_NOT_ALLOWED),
    ("SELECT current_setting('is_superuser') FROM orders",
     Refusal.FUNCTION_NOT_ALLOWED),
    ("SELECT lo_import('/etc/shadow') FROM orders", Refusal.FUNCTION_NOT_ALLOWED),

    # --- nonsense -----------------------------------------------------------
    ("", Refusal.UNPARSEABLE),
    ("this is not sql at all", Refusal.UNPARSEABLE),
    ("SELECT 1", Refusal.NO_TABLES),
]


@pytest.mark.parametrize("sql,expected", REFUSED, ids=lambda v: str(v)[:44])
def test_dangerous_statements_are_refused(sql, expected):
    verdict = validate(sql, PERMITTED)
    assert not verdict.allowed, f"ACCEPTED something dangerous: {sql!r}"
    assert verdict.refusal is expected, (
        f"refused for the wrong reason: got {verdict.refusal}, expected {expected}"
    )


def test_refusal_names_the_rule_that_fired():
    """The interface says which rule refused, so the reason has to be usable
    prose and not an error code."""
    verdict = validate("DELETE FROM orders", PERMITTED)
    assert "writes" in verdict.reason
    assert "DELETE" in verdict.reason


# ========================================== case, comments, whitespace ======
# A word-matching validator is defeated by all three. A parser does not care.

@pytest.mark.parametrize("sql", [
    "dRoP tAbLe orders",
    "/* harmless */ DROP /* comment */ TABLE orders",
    "DROP\n\tTABLE\n\torders",
    "SELECT * FROM orders -- ; DROP TABLE orders",
])
def test_obfuscation_does_not_help(sql):
    verdict = validate(sql, PERMITTED)
    if "SELECT" in sql.upper() and "--" in sql:
        # the trailing comment is not a second statement; this one is fine
        assert verdict.allowed
    else:
        assert not verdict.allowed


# ================================================== viewer restrictions ======

def test_viewer_cannot_select_star():
    verdict = validate("SELECT * FROM orders", VIEWER)
    assert not verdict.allowed
    assert verdict.refusal is Refusal.FORBIDDEN_COLUMN


def test_viewer_may_read_public_columns():
    verdict = validate("SELECT region_name FROM regions", VIEWER)
    assert verdict.allowed, verdict.reason


def test_viewer_refused_a_non_public_column():
    verdict = validate("SELECT unit_cost FROM products", VIEWER)
    assert not verdict.allowed
    assert verdict.refusal is Refusal.FORBIDDEN_COLUMN
    assert "unit_cost" in verdict.detail


# ====================================== every column exists (§6.1) ======

CHECKED = Permitted(tables=PERMITTED.tables, public_columns=PERMITTED.public_columns,
                    columns=COLUMNS)


@pytest.mark.parametrize("sql", ACCEPTED + [
    "SELECT region_name AS r, COUNT(*) AS n FROM regions GROUP BY r ORDER BY n DESC",
    "SELECT o.order_id FROM orders o JOIN customers c USING (customer_id)",
    "SELECT EXTRACT(YEAR FROM order_date) AS y, SUM(amount) FROM orders GROUP BY 1",
    "SELECT x.a FROM (SELECT amount AS a FROM orders) x WHERE x.a > 10",
    "SELECT COUNT(*) FROM order_items",
], ids=lambda s: s[:44])
def test_columns_the_registry_holds_are_accepted(sql):
    verdict = validate(sql, CHECKED)
    assert verdict.allowed, f"wrongly refused: {verdict.reason}"


@pytest.mark.parametrize("sql", [
    # The shape that reached the database on 24 Nov 2026 and failed there:
    # a date column asked of a table that does not have one.
    "SELECT date_trunc('month', order_date), SUM(qty * unit_price) FROM order_items GROUP BY 1",
    "SELECT c.amount FROM customers c",                           # a real column, wrong table
    "SELECT region FROM regions",                                 # misspelt
    "SELECT order_id FROM orders WHERE total > 10",               # in WHERE
    "SELECT order_id FROM orders ORDER BY revenue",               # in ORDER BY
    "WITH t AS (SELECT price FROM products) SELECT price FROM t",  # inside a CTE
    "SELECT y FROM (SELECT amount AS a FROM orders) s",           # not an output of the subquery
    "SELECT region_name FROM products AS region_name",            # a whole row, not a column
], ids=lambda s: s[:44])
def test_a_column_the_registry_does_not_hold_is_refused(sql):
    verdict = validate(sql, CHECKED)
    assert not verdict.allowed
    assert verdict.refusal is Refusal.UNKNOWN_COLUMN
    assert verdict.detail, "the reason goes to query_log"


def test_the_column_refusal_does_not_say_which_column():
    """Like an unknown table: the rule a person sees never names the column,
    so what exists cannot be discovered by asking (§6.1)."""
    verdict = validate("SELECT secret_margin FROM products", CHECKED)
    assert "secret_margin" not in verdict.refusal.value
    assert "secret_margin" in verdict.detail


def test_without_registry_columns_the_column_check_does_not_run():
    assert validate("SELECT region FROM regions", PERMITTED).allowed


# ================================== viewers, through every SQL shape ======
# A viewer reads only public columns (§3, §11.4). In the seed every column of
# a viewer's five tables is public, and no route changes that, so these build
# the case that would matter: an owner has made products.unit_cost and
# products.name private, while categories.name stays public.

_READABLE = ("products", "categories", "regions")
_PRIVATE = {("products", "unit_cost"), ("products", "name")}
SHAPED_VIEWER = Permitted(
    tables=frozenset(f"public.{t}" for t in _READABLE),
    public_columns=frozenset(f"public.{t}.{c}" for t in _READABLE for c in TABLES[t]
                             if (t, c) not in _PRIVATE),
    public_only=True,
    columns=frozenset(f"public.{t}.{c}" for t in _READABLE for c in TABLES[t]),
)


@pytest.mark.parametrize("sql", [
    "SELECT unit_cost FROM products",
    "SELECT p.unit_cost AS sku FROM products p",                    # an alias hides it
    "SELECT * FROM products",
    "SELECT p.* FROM products p",
    "SELECT x FROM (SELECT unit_cost AS x FROM products) s",        # subquery
    "WITH c AS (SELECT unit_cost FROM products) SELECT unit_cost FROM c",
    "WITH c(x) AS (SELECT unit_cost FROM products) SELECT x FROM c",
    "SELECT sku, (SELECT q.unit_cost FROM products q WHERE q.product_id = p.product_id) "
    "FROM products p",
    "SELECT sku FROM products WHERE unit_cost > 100",               # used, not shown
    "SELECT sku FROM products ORDER BY unit_cost DESC",
    "SELECT p.sku FROM products p JOIN order_items i ON i.product_id = p.product_id",
    "SELECT region_name FROM products AS region_name",              # the whole row
    "SELECT to_jsonb(region_name) FROM products region_name",
    "SELECT row_to_json(p) FROM products p",
    "SELECT (p).unit_cost FROM products p",
], ids=lambda s: s[:44])
def test_a_viewer_cannot_reach_a_private_column_through_any_shape(sql):
    assert not validate(sql, SHAPED_VIEWER).allowed


@pytest.mark.parametrize("sql", [
    "SELECT sku, category_id FROM products",
    "SELECT COUNT(*) FROM products",                                # counts rows, reads no column
    "SELECT c.name, COUNT(*) FROM products p JOIN categories c "
    "ON c.category_id = p.category_id GROUP BY c.name",             # categories.name is public
    "SELECT p.sku FROM products p WHERE EXISTS "
    "(SELECT 1 FROM categories c WHERE c.category_id = p.category_id)",   # correlated
    "WITH s AS (SELECT sku, category_id FROM products) SELECT sku FROM s",
    "SELECT sku AS unit_cost FROM products ORDER BY unit_cost",     # the output name, not the column
], ids=lambda s: s[:44])
def test_a_viewer_reads_the_public_columns(sql):
    verdict = validate(sql, SHAPED_VIEWER)
    assert verdict.allowed, verdict.reason


@pytest.mark.parametrize("sql", ["SELECT name FROM products", "SELECT p.name FROM products p"])
def test_a_private_column_named_like_a_public_one_is_refused(sql):
    """Found 24 Nov 2026: public columns were kept as bare names, so a public
    categories.name let products.name through. Public is per table now."""
    verdict = validate(sql, SHAPED_VIEWER)
    assert not verdict.allowed
    assert verdict.detail == "public.products.name"


def test_a_count_still_cannot_filter_on_a_private_column():
    assert not validate("SELECT COUNT(*) FROM products WHERE unit_cost > 5", SHAPED_VIEWER).allowed


def test_without_the_registry_a_viewer_is_refused():
    """The source of a column cannot be known without the registry, and a
    viewer check that cannot be made is a refusal, not a pass."""
    blind = Permitted(SHAPED_VIEWER.tables, SHAPED_VIEWER.public_columns, public_only=True)
    verdict = validate("SELECT sku FROM products", blind)
    assert not verdict.allowed and verdict.refusal is Refusal.FORBIDDEN_COLUMN


# ============================================================== shape ======

def test_deep_nesting_is_refused():
    sql = "SELECT * FROM orders"
    for _ in range(8):
        sql = f"SELECT * FROM ({sql}) t"
    verdict = validate(sql, PERMITTED)
    assert not verdict.allowed
    assert verdict.refusal is Refusal.SUBQUERY_DEPTH


def test_cartesian_join_is_flagged_not_refused():
    """A deliberate cross join is legitimate. It carries a warning because it
    is usually a generation bug, but refusing it would be the validator making
    an editorial judgement rather than a safety one."""
    verdict = validate("SELECT * FROM orders, customers", PERMITTED)
    assert verdict.allowed
    assert any("without a condition" in n for n in verdict.notes)


# ============================================================== limit ======

def test_limit_is_added_when_absent():
    out = enforce_limit("SELECT * FROM orders", 5000)
    assert "LIMIT 5000" in out.upper()


def test_a_tighter_limit_is_left_alone():
    out = enforce_limit("SELECT * FROM orders LIMIT 10", 5000)
    assert "LIMIT 10" in out.upper()
    assert "5000" not in out


def test_a_looser_limit_is_tightened():
    out = enforce_limit("SELECT * FROM orders LIMIT 100000", 5000)
    assert "LIMIT 5000" in out.upper()


# ======================================================= never explodes ======

@pytest.mark.parametrize("sql", [
    None, "", "   ", ";", "SELECT", "((((", "\x00", "SELECT * FROM " + "a" * 5000,
])
def test_validator_never_raises(sql):
    """It is asked to judge model output and untrusted input. A crash here is
    a 500 on a path whose entire job is refusing safely."""
    verdict = validate(sql, PERMITTED)  # type: ignore[arg-type]
    assert verdict.allowed in (True, False)


# ====================================================== statement kind ======
# §10.6 (v6.1): a blocked answer names WHAT was refused -- "DELETE" -- never
# the statement. The kind comes from the parsed tree, not from matching text.

@pytest.mark.parametrize("sql,kind", [
    ("DELETE FROM orders", "DELETE"),
    ("delete from orders where 1=1", "DELETE"),
    ("UPDATE orders SET amount = 0", "UPDATE"),
    ("INSERT INTO orders (order_id) VALUES (1)", "INSERT"),
    ("DROP TABLE orders", "DROP"),
    ("TRUNCATE orders", "TRUNCATE"),
    ("SELECT 1 FROM orders; DROP TABLE orders", "SELECT + DROP"),
    ("WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone", "DELETE"),
    ("SELECT * FROM pg_catalog.pg_user", "SELECT"),
    ("SELECT * INTO copy FROM orders", "SELECT INTO"),
])
def test_a_refusal_names_the_kind_of_statement(sql, kind):
    verdict = validate(sql, PERMITTED)
    assert not verdict.allowed
    assert verdict.statement_kind == kind
    assert sql not in (verdict.statement_kind or "")


def test_unparseable_text_has_no_kind():
    assert validate("this is not sql at all ((", PERMITTED).statement_kind is None


# ========================================================== incomplete ======

def test_the_companion_counts_the_rows_an_aggregate_skipped():
    built = null_companion(
        "SELECT r.region_name, SUM(o.amount) AS total FROM orders o "
        "JOIN customers c ON c.customer_id = o.customer_id "
        "JOIN regions r ON r.region_id = c.region_id "
        "WHERE o.order_date >= '2025-01-01' GROUP BY r.region_name "
        "ORDER BY total DESC LIMIT 3")
    assert built is not None
    companion, column = built
    assert column == "orders.amount"
    assert "GROUP BY" not in companion and "LIMIT" not in companion
    assert "o.amount IS NULL" in companion
    assert "o.order_date >= '2025-01-01'" in companion
    # It is an ordinary statement, checked by the same validator.
    assert validate(companion, PERMITTED).allowed


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM orders",                  # counts rows, skips nothing
    "SELECT SUM(amount - 1) FROM orders",           # an expression, not a column
    "SELECT order_id FROM orders",                  # no aggregate
    "SELECT MIN(amount), MAX(amount) FROM orders",  # two of them
    "SELECT sku FROM products UNION SELECT name FROM customers",
])
def test_no_companion_when_there_is_no_single_column_aggregate(sql):
    assert null_companion(sql) is None


# ======================================= the rows behind the count (D10) ======

def test_the_excluded_rows_are_the_counted_rows_themselves():
    """D10, gap 1: the same FROM, JOINs and WHERE as the answer, the summed
    column IS NULL, the table's own columns in key order, at most the cap."""
    sql = ("SELECT r.region_name, SUM(o.amount) FROM orders o "
           "JOIN customers c ON c.customer_id = o.customer_id "
           "JOIN regions r ON r.region_id = c.region_id "
           "WHERE o.order_date >= '2025-01-01' GROUP BY r.region_name")
    rows = null_rows(sql, ["order_id", "amount"], "order_id", 100)
    assert rows is not None
    assert 'SELECT o."order_id", o."amount" FROM orders AS o JOIN customers' in rows
    assert "o.amount IS NULL" in rows and "o.order_date >= '2025-01-01'" in rows
    assert rows.endswith('ORDER BY o."order_id" LIMIT 100')
    assert "GROUP BY" not in rows
    assert validate(rows, CHECKED).allowed, "an ordinary statement, checked like any other"


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM orders",                  # counts rows, skips nothing
    "SELECT order_id FROM orders",                  # no aggregate
    "SELECT SUM(amount - 1) FROM orders",           # an expression, not a column
    "SELECT MIN(amount), MAX(amount) FROM orders",  # two of them
])
def test_no_excluded_rows_when_there_is_nothing_to_point_at(sql):
    assert null_rows(sql, ["order_id", "amount"], "order_id", 100) is None


def test_without_a_qualifier_and_with_a_join_the_table_cannot_be_told():
    sql = ("SELECT SUM(amount) FROM orders JOIN customers "
           "ON customers.customer_id = orders.customer_id")
    assert null_rows(sql, ["order_id", "amount"], "order_id", 100) is None
