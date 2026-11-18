"""Model A's table text is the same in serving and in training (step 2).

The API builds the text MiniLM embeds for each table in core/schema_retriever.py
(EmbeddingRetriever, fed by api/routes_ask.py's registry reader); training
builds it in ml/warehouse.py (fed by its own registry reader). If the two ever
differ, the model is searched with text it was never trained on, nothing
fails, and retrieval just gets quietly worse. ml/ and app/ exchange files
only, never imports (§2.3), so this file is what holds the two together.

Each table's text names every column with its description: the descriptions
are what tell orders.amount from purchase_orders.amount.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from core.schema_retriever import Column, EmbeddingRetriever
from db.introspect import _describe
from ml.warehouse import table_documents
from scripts.seed_warehouse import FOREIGN_KEYS, TABLES

ORDERS = (
    "table orders with columns order_id (identifier of an order), customer_id "
    "(the customer this order belongs to), order_date (the date of the order), "
    "amount (amount of an order, in money), employee_id (the employee this order "
    "belongs to)"
)
PURCHASE_ORDERS = (
    "table purchase_orders with columns po_id (identifier of a purchase order), "
    "supplier_id (the supplier this purchase order belongs to), ordered_on (the "
    "date the purchase order was ordered), amount (amount of a purchase order, in "
    "money), status (status of a purchase order)"
)


def _warehouse_columns() -> list[Column]:
    """The 18 tables as introspection registers them, in registry order."""
    references = {(t, c): f"public.{rt}.{rc}" for t, c, rt, rc in FOREIGN_KEYS}
    return [
        Column(schema_name="public", table_name=table, column_name=column,
               data_type="text",
               description=_describe(table, column, is_key=(i == 0),
                                     references_to=references.get((table, column))),
               references_to=references.get((table, column)))
        for table, columns in TABLES.items() for i, column in enumerate(columns)
    ]


class _CapturingEncoder:
    """Records the table texts the API's index is built from."""

    def __init__(self) -> None:
        self.tables: list[str] = []

    def encode(self, texts, **kwargs):
        self.tables += [t for t in texts if t.startswith("table ")]
        return np.ones((len(texts), 2), dtype="float32") / np.sqrt(2)


def _served_text(columns: list[Column]) -> dict[str, str]:
    retriever = EmbeddingRetriever(checkpoint="ignored")
    encoder = _CapturingEncoder()
    retriever._model = encoder                  # noqa: SLF001 - the seam
    retriever.search("which region sold the most", columns)
    return {text.split(" ")[1]: text for text in encoder.tables}


def test_serving_and_training_build_identical_text_for_every_table():
    columns = _warehouse_columns()
    served = _served_text(columns)
    trained = table_documents(columns)

    assert len(served) == len(trained) == 18
    for table in TABLES:
        assert served[table] == trained[table], table


def test_the_text_carries_every_column_with_its_description():
    trained = table_documents(_warehouse_columns())
    assert trained["orders"] == ORDERS
    assert trained["purchase_orders"] == PURCHASE_ORDERS


def test_every_table_text_fits_minilm():
    """MiniLM reads 256 tokens and drops the rest without a word."""
    checkpoint = Path("ml/checkpoints/retriever")
    if not (checkpoint / "tokenizer.json").exists():
        pytest.skip("no retriever checkpoint here to read its tokenizer from")
    tokenizer = pytest.importorskip("transformers").AutoTokenizer.from_pretrained(
        str(checkpoint))
    for table, text in table_documents(_warehouse_columns()).items():
        assert len(tokenizer(text)["input_ids"]) <= 256, table


@pytest.mark.skipif(
    not os.environ.get("META_DSN", "").startswith("postgresql"),
    reason="needs the bootstrapped Postgres; run `make test`",
)
def test_the_two_registry_readers_agree_on_the_live_registry():
    """The real readers, on the real registry: the API's _registry_columns
    and ml/warehouse.py's registry_columns, for the seeded warehouse."""
    from sqlalchemy import select  # noqa: PLC0415

    from api.routes_ask import _registry_columns  # noqa: PLC0415
    from app.config import load  # noqa: PLC0415
    from db.engines import Engines  # noqa: PLC0415
    from db.entities import Connection  # noqa: PLC0415
    from db.session import SessionFactory  # noqa: PLC0415
    from ml.warehouse import registry_columns  # noqa: PLC0415

    engines = Engines(load())
    try:
        with SessionFactory(engines.meta)() as session:
            connection = session.scalar(select(Connection).where(
                Connection.name == "northwind_sales"))
            served_columns = _registry_columns(session, connection.id)
    finally:
        engines.dispose()

    served = _served_text(served_columns)
    trained = table_documents(registry_columns("northwind_sales"))
    assert served == trained
    assert len(trained) == 18
