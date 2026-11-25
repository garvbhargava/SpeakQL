"""How a schema is written down for the models. Training and inference share it.

The single most expensive mistake available here is serialising the schema one
way during training and another way at request time. The model would still
answer, fluently, and be quietly worse at it -- with nothing in any log to say
why. So both sides call into `core.schema_retriever`, and this module is the
only bridge: it turns the shapes the training data comes in (Spider's
tables.json, the warehouse registry) into the shapes those functions take.
"""

from __future__ import annotations

import random

from core.schema_retriever import (
    MAX_SENT, MIN_SENT, Column, Scored, SchemaContext, complete_join_paths,
    context_for,
)
from core.sql_generator import model_input

MAX_TABLES = 6

# Re-exported so ml/ has one import for the input format, and core/ owns it.
to_input = model_input


def columns_for(tables: dict[str, list[str]], foreign_keys: list[dict],
                schema_name: str = "public") -> list[Column]:
    """{table: [column, ...]} plus foreign keys -> the registry's own shape."""
    references: dict[tuple[str, str], str] = {
        (fk["table"], fk["column"]):
            f"{schema_name}.{fk['references_table']}.{fk['references_column']}"
        for fk in foreign_keys
    }
    return [
        Column(
            schema_name=schema_name, table_name=table, column_name=column,
            data_type="text", description=None, is_public=True,
            references_to=references.get((table, column)),
            # Spider does not record nullability, and the compact form only
            # marks it -- claiming NOT NULL here would be inventing a fact.
            is_nullable=True,
        )
        for table, columns in tables.items()
        for column in columns
    ]


def scored_for(columns: list[Column], chosen: list[str],
               schema_name: str = "public") -> list[Scored]:
    by_table: dict[str, list[Column]] = {}
    for column in columns:
        by_table.setdefault(column.table_name, []).append(column)
    return [Scored(f"{schema_name}.{name}", 1.0, by_table[name])
            for name in chosen if name in by_table]


def context_object(columns: list[Column], chosen: list[str]) -> SchemaContext:
    """Both forms at once -- what the route hands a generator."""
    return context_for(scored_for(columns, chosen))


def choose_tables(columns: list[Column], gold: list[str], rng: random.Random,
                  *, max_tables: int = MAX_TABLES) -> list[str]:
    """The tables retrieval would have returned: gold plus a few distractors.

    Training on gold tables alone would teach the model that every table it is
    given belongs in the query -- and then retrieval, which returns a few
    extra by design, would be the thing that broke it.
    """
    available = sorted({c.table_name for c in columns})
    distractors = [t for t in available if t not in gold]
    rng.shuffle(distractors)
    chosen = list(gold) + distractors[: max(0, max_tables - len(gold))]
    rng.shuffle(chosen)
    return chosen


def training_context(columns: list[Column], gold: list[str],
                     rng: random.Random, *, max_tables: int = MAX_TABLES) -> str:
    """The compact serialisation CodeT5 is trained on."""
    chosen = choose_tables(columns, gold, rng, max_tables=max_tables)
    return context_object(columns, chosen).compact


# Tokens kept free for "question: ... | schema: " when a schema is cut to fit
# the model's input window.
QUESTION_TOKENS = 40


def api_schema_context(retriever, columns: list[Column], question: str) -> SchemaContext:
    """Exactly what the API sends CodeT5 for a question: Model A's ranking
    under its own rule (MIN_SENT to MAX_SENT tables), then the join paths,
    both forms -- the calls api/routes_ask.py makes at step 4, in the same
    order. A table retrieval missed is missing here too, and nothing is cut
    to fit: the generator truncates at its window, as it does when serving."""
    return context_for(complete_join_paths(retriever.search(question, columns), columns))


def training_schema_context(retriever, columns: list[Column], question: str,
                            gold: list[str], *, fits=None) -> SchemaContext:
    """The schema a warehouse question is trained with: what the API sends
    for it (api_schema_context), plus any gold table retrieval missed, so the
    target never names a table the input does not show.

    The neighbours are the API's own -- purchase_orders beside orders, because
    that is what Model A ranks next to it -- rather than random tables, so the
    model learns to tell apart the tables it will actually be shown together.
    `columns` are the registry's (ml/warehouse.py registry_columns), so
    nullability is marked exactly as serving marks it. A missed gold table
    goes last; then, while the schema is past MAX_SENT or past the window
    (`fits`), the lowest-ranked table that is not gold is dropped -- never a
    gold one, and never below MIN_SENT.
    """
    scored = complete_join_paths(retriever.search(question, columns), columns)
    sent = [s for s in scored if s.above_cutoff]

    by_table: dict[str, list[Column]] = {}
    for column in columns:
        by_table.setdefault(column.qualified_table, []).append(column)
    qualified = {table.split(".")[-1]: table for table in by_table}
    needed = {qualified[name] for name in gold if name in qualified}
    present = {s.table for s in sent}
    for table in sorted(needed - present):
        sent.append(Scored(table, 1.0, by_table[table]))

    def drop_one() -> bool:
        if len(sent) <= MIN_SENT:
            return False
        spare = next((s for s in reversed(sent) if s.table not in needed), None)
        if spare is None:
            return False
        sent.remove(spare)
        return True

    while len(sent) > MAX_SENT and drop_one():
        pass
    context = context_for(sent)
    while fits is not None and not fits(context.compact) and drop_one():
        context = context_for(sent)
    return context
