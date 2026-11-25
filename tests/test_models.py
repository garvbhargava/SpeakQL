"""The seams between the two trained models and the pipeline.

Not the models themselves -- their accuracy is measured by ml/*_eval.py
against a real warehouse, and a checkpoint is too large to keep in a test
suite. What is tested here is everything around them that can break without
either model noticing:

    the input format, which is a CONTRACT between training and inference
    retrieval's ranking, cutoff and join-path completion
    the confidence the router routes on
    that a missing checkpoint degrades to Gemma instead of failing

Every one of these can be wrong while the model is perfectly good, and none of
them would show up as an error -- only as a worse answer.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.router import Route, route
from core.schema_retriever import (
    MAX_SENT, MIN_SENT, Column, EmbeddingRetriever, LexicalRetriever,
    complete_join_paths, context_for, table_document, to_compact_schema,
    to_schema_text, top_similarity,
)
from core.sql_generator import Candidate, CodeT5Generator, Generator, model_input
from core.validator import Permitted

WAREHOUSE = {
    "regions": [("region_id", None), ("region_name", None)],
    "customers": [("customer_id", None), ("name", None),
                  ("region_id", "public.regions.region_id"), ("created_at", None)],
    "orders": [("order_id", None), ("customer_id", "public.customers.customer_id"),
               ("order_date", None), ("amount", None)],
    "shipments": [("shipment_id", None), ("order_id", "public.orders.order_id"),
                  ("shipped_on", None), ("carrier", None), ("units", None)],
}

COLUMNS = [
    Column("public", table, name, "text", None, True, reference,
           is_nullable=(name == "units"))
    for table, columns in WAREHOUSE.items() for name, reference in columns
]


def _scored(*tables):
    from core.schema_retriever import Scored  # noqa: PLC0415
    by_table: dict[str, list[Column]] = {}
    for column in COLUMNS:
        by_table.setdefault(column.table_name, []).append(column)
    return [Scored(f"public.{t}", 0.9, by_table[t]) for t in tables]


# ====================================================== the input format ====

def test_the_model_input_format_is_pinned():
    """This exact string is what ml/generator_train.py trains on.

    If it changes without retraining, the model is being asked a question in a
    language it was not taught -- and it will answer anyway, slightly worse,
    with nothing in any log to say why. Changing this line means retraining,
    and this test is here to make that a decision rather than an accident.
    """
    assert model_input("Which region sold most?", "orders : order_id , amount") == (
        "question: Which region sold most? | schema: orders : order_id , amount"
    )


def test_the_table_document_format_is_pinned():
    """Likewise for Model A: the index is built from this text."""
    assert table_document("orders", ["order_id", "amount"]) == (
        "table orders with columns order_id, amount"
    )


def test_both_schema_forms_carry_the_join_path():
    context = context_for(_scored("orders", "customers"))
    assert "REFERENCES public.customers (customer_id)" in context.ddl
    assert "customer_id -> customers.customer_id" in context.compact
    assert context.tables == ("public.orders", "public.customers")
    assert bool(context) is True


def test_the_compact_form_marks_what_can_be_missing():
    """CodeT5 sees "units?" and writes IS NULL; without it, units = 0."""
    compact = to_compact_schema(_scored("shipments"))
    assert "units?" in compact
    assert "carrier ," in compact or compact.endswith("carrier")


def test_a_viewer_never_sees_a_private_column_in_either_form():
    private = [Column("public", "orders", "amount", "numeric", None, False)]
    from core.schema_retriever import Scored  # noqa: PLC0415
    scored = [Scored("public.orders", 0.9, private)]
    assert to_schema_text(scored, public_only=True) == ""
    assert to_compact_schema(scored, public_only=True) == ""


# ========================================================= join completion ==

def test_the_bridge_table_is_added():
    """"Sales by region" scores orders and regions. customers is the only way
    between them and the question never mentions it."""
    retrieved = LexicalRetriever().search(
        "Which region had the highest total order amount?", COLUMNS)
    completed = complete_join_paths(retrieved, COLUMNS)

    tables = {s.table for s in completed if s.above_cutoff}
    assert "public.customers" in tables
    assert any(s.bridge for s in completed if s.table == "public.customers")


def test_a_single_table_question_gets_no_bridges():
    retrieved = LexicalRetriever().search(
        "How many shipments have no units recorded?", COLUMNS)
    completed = complete_join_paths(retrieved, COLUMNS)
    assert not [s for s in completed if s.bridge]


def test_the_join_path_is_stated_for_the_tables_that_are_sent():
    ddl = to_schema_text(_scored("orders", "customers", "regions"))
    assert "-- join path:" in ddl
    assert "public.orders.customer_id = public.customers.customer_id" in ddl


# ======================================================= Model A ranking ====

class _FakeEncoder:
    """Cosine by hand: "region" questions point at regions, and so on."""

    def __init__(self, table_scores: dict[str, float]):
        self.table_scores = table_scores

    def encode(self, texts, **kwargs):
        import numpy as np  # noqa: PLC0415

        vectors = []
        for text in texts:
            if text.startswith("table "):
                name = text.split(" ")[1]
                angle = self.table_scores.get(name, 0.0)
            else:
                angle = 1.0
            vectors.append([angle, (1 - angle ** 2) ** 0.5])
        return np.array(vectors, dtype="float32")


def _retriever(scores) -> EmbeddingRetriever:
    retriever = EmbeddingRetriever(checkpoint="ignored")
    retriever._model = _FakeEncoder(scores)      # noqa: SLF001 - that is the seam
    return retriever


def test_the_embedding_retriever_ranks_by_similarity():
    retriever = _retriever({"orders": 0.95, "customers": 0.80,
                            "regions": 0.75, "shipments": 0.05})
    results = retriever.search("what did we sell", COLUMNS, k=4)

    assert [s.table for s in results][:2] == ["public.orders", "public.customers"]
    assert results[0].score > results[-1].score


def test_retrieval_reports_how_close_the_best_table_is():
    """§4.1 step 4 refuses when even the best table is far from the
    question. The raw cosine is kept on every table -- including the ones the
    MIN_SENT floor sends anyway -- so the floor cannot hide a poor match."""
    retriever = _retriever({"shipments": 0.99, "orders": 0.10,
                            "customers": 0.05, "regions": 0.01})
    results = retriever.search("which carrier shipped the most units", COLUMNS, k=4)
    assert top_similarity(results) == 0.99
    orders = next(s for s in results if s.table == "public.orders")
    assert orders.above_cutoff and orders.similarity == 0.1

    unrelated = _retriever({"orders": 0.2, "customers": 0.1, "regions": 0.05,
                            "shipments": 0.0}).search("weather tomorrow", COLUMNS, k=4)
    assert top_similarity(unrelated) == 0.2


def test_lexical_retrieval_has_no_similarity_to_refuse_on():
    assert top_similarity(LexicalRetriever().search("total amount of orders", COLUMNS)) is None


def test_an_unrelated_table_falls_below_the_cutoff():
    """On a six-table warehouse nothing is pruned; on a registered database
    with two hundred tables, almost everything is. The margin is what does it."""
    retriever = _retriever({"orders": 0.99, "customers": 0.98,
                            "regions": 0.97, "shipments": 0.10})
    results = retriever.search("what did we sell", COLUMNS, k=4)

    dropped = [s for s in results if not s.above_cutoff]
    assert [s.table for s in dropped] == ["public.shipments"]


def test_the_top_three_are_sent_however_far_below_the_best():
    """The margin prunes only after the third table (MIN_SENT). Training
    shows CodeT5 three to eleven tables; one confident match used to send it
    a single table, a size it never saw, and it wrote "the most units" as
    ORDER BY COUNT(*)."""
    retriever = _retriever({"shipments": 0.99, "orders": 0.10,
                            "customers": 0.05, "regions": 0.01})
    results = retriever.search("which carrier shipped the most units", COLUMNS, k=4)

    sent = [s.table for s in results if s.above_cutoff]
    assert sent == ["public.shipments", "public.orders", "public.customers"]
    assert MIN_SENT == 3


def test_a_schema_smaller_than_three_tables_sends_what_there_is():
    two = [c for c in COLUMNS if c.table_name in ("regions", "customers")]
    results = _retriever({"regions": 0.9, "customers": 0.1}).search("regions", two)
    assert sorted(s.table for s in results if s.above_cutoff) == [
        "public.customers", "public.regions"]


def _hub() -> list[Column]:
    """hub <- b1 <- l1, hub <- b2 <- l2, ... : every leaf reaches the hub
    through a bridge table of its own."""
    columns = [Column("public", "hub", "id", "integer", None, True)]
    for i in range(1, 8):
        columns += [
            Column("public", f"b{i}", "id", "integer", None, True),
            Column("public", f"b{i}", "hub_id", "integer", None, True, "public.hub.id"),
            Column("public", f"l{i}", "id", "integer", None, True),
            Column("public", f"l{i}", "b_id", "integer", None, True, f"public.b{i}.id"),
        ]
    return columns


def test_never_more_than_eleven_tables_are_sent():
    """MAX_SENT: DEFAULT_K retrieved plus three bridges, the most training
    shows. A bridge that would pass it is not added, and a ranking that is
    already past it is cut to it, best first."""
    from core.schema_retriever import Scored  # noqa: PLC0415

    columns = _hub()
    by_table: dict[str, list[Column]] = {}
    for column in columns:
        by_table.setdefault(column.qualified_table, []).append(column)

    # The hub and seven leaves retrieved: seven bridges wanted.
    retrieved = [Scored("public.hub", 0.9, by_table["public.hub"])] + [
        Scored(f"public.l{i}", 0.8, by_table[f"public.l{i}"]) for i in range(1, 8)]
    for bridges in (3, 10):                # the default limit, and a generous one
        sent = [s for s in complete_join_paths(retrieved, columns, limit=bridges)
                if s.above_cutoff]
        assert len(sent) == MAX_SENT == 11
        assert [s.table for s in sent][:8] == [s.table for s in retrieved]

    # A ranking of fifteen, all above the cutoff, is cut to the best eleven.
    names = sorted(by_table)
    many = [Scored(name, 0.9 - n / 100, by_table[name]) for n, name in enumerate(names)]
    sent = [s.table for s in complete_join_paths(many, columns) if s.above_cutoff]
    assert sent == names[:11]


def test_the_index_is_built_once_per_schema():
    retriever = _retriever({"orders": 0.9})
    retriever.search("first", COLUMNS)
    cached = len(retriever._cache)              # noqa: SLF001
    retriever.search("second", COLUMNS)
    assert len(retriever._cache) == cached == 1  # noqa: SLF001


# ====================================================== Model B wrapper =====

class _FakeTokenizer:
    pad_token_id = 0

    def __call__(self, texts, **kwargs):
        import torch  # noqa: PLC0415
        self.seen = texts
        return {"input_ids": torch.tensor([[1, 2, 3]]),
                "attention_mask": torch.tensor([[1, 1, 1]])}

    def decode(self, sequence, **kwargs):
        return "SELECT region_name FROM public.regions"


class _FakeModel:
    def __init__(self, score: float):
        self.score = score

    def generate(self, **kwargs):
        import torch  # noqa: PLC0415
        return SimpleNamespace(
            sequences=torch.tensor([[1, 2, 3]]),
            sequences_scores=torch.tensor([self.score]),
        )


def _codet5(score: float) -> CodeT5Generator:
    pytest.importorskip("torch")
    generator = CodeT5Generator("ignored")
    generator._model = _FakeModel(score)        # noqa: SLF001
    generator._tokenizer = _FakeTokenizer()     # noqa: SLF001
    return generator


def test_confidence_is_the_length_normalised_beam_score():
    """exp(sequences_scores) with length_penalty 1.0 is the per-token
    geometric mean probability -- comparable across lengths, which is the
    whole reason to normalise. The router routes on this number."""
    import math  # noqa: PLC0415

    assert _codet5(math.log(0.9)).generate("q", "s").confidence == 0.9
    assert _codet5(math.log(0.3)).generate("q", "s").confidence == 0.3


def test_the_generator_is_asked_in_the_trained_format():
    generator = _codet5(-0.1)
    context = context_for(_scored("regions"))
    generator.generate("Which region?", context)
    assert generator._tokenizer.seen == [  # noqa: SLF001
        model_input("Which region?", context.compact)
    ]


def test_a_missing_checkpoint_is_not_an_error():
    assert CodeT5Generator("nowhere/at/all").available() is False
    assert CodeT5Generator(None).available() is False


# ============================================================== routing =====

class _Refuses(Generator):
    name = "absent"

    def generate(self, question, schema):
        raise NotImplementedError("no checkpoint")


class _Writes(Generator):
    def __init__(self, sql: str, confidence: float, name: str = "stub"):
        self.sql, self.confidence, self.name = sql, confidence, name

    def generate(self, question, schema):
        return Candidate(self.sql, self.confidence, self.name)


PERMITTED = Permitted(frozenset({"public.regions"}))
BANDS = {"high": 0.63, "low": 0.47}       # §5.2, the defaults in app/config.py


def test_without_a_checkpoint_the_fallback_answers():
    """An untrained checkout still answers, through Gemma. That is the
    off-the-shelf baseline, not a broken state."""
    result = route("q", "schema", PERMITTED,
                   primary=_Refuses(),
                   fallback=_Writes("SELECT region_name FROM public.regions", 0.8),
                   **BANDS)
    assert result.route is Route.ESCALATED
    assert result.ok


def test_no_generator_at_all_is_not_reported_as_a_refusal():
    """Nothing was refused -- there was nothing to refuse. Reporting this as
    "Layer 2 refused it" points at the validator, which never ran."""
    result = route("q", "schema", PERMITTED, primary=_Refuses(), fallback=None,
                   **BANDS)
    assert result.route is Route.UNAVAILABLE
    assert not result.ok
    assert "no generator" in result.note


def test_low_confidence_escalates_and_the_fallback_is_validated_too():
    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT region_name FROM public.regions", 0.2,
                                   "codet5-small"),
                   fallback=_Writes("SELECT * FROM other_tenant.payroll", 0.9),
                   **BANDS)
    # The fallback's answer is refused by the SAME validator. A bigger model
    # is given no more trust.
    assert result.route is Route.REFUSED


def test_a_confident_local_answer_never_calls_the_fallback():
    called = []

    class _Counts(_Writes):
        def generate(self, question, schema):
            called.append(1)
            return super().generate(question, schema)

    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT region_name FROM public.regions", 0.91,
                                   "codet5-small"),
                   fallback=_Counts("SELECT 1", 0.99),
                   **BANDS)
    assert result.route is Route.LOCAL
    assert result.generator == "codet5-small"
    assert not called, "the fallback ran for an answer that was already good"


def test_a_fallback_that_declines_is_a_refusal():
    """Decision 8 (step 3): Gemma saying CANNOT_ANSWER is an honest refusal.
    It used to be read as "the fallback was unreachable", which kept an
    uncertain local answer or reported the local SQL as blocked."""
    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT region_name FROM public.regions", 0.2,
                                   "codet5-small"),
                   fallback=_Writes("", 0.0, "gemma3:4b"),
                   **BANDS)
    assert result.route is Route.CANNOT_ANSWER
    assert not result.ok


def test_no_valid_local_sql_and_no_fallback_is_unavailable_not_blocked():
    """§4.1 step 8: Gemma down and no valid local SQL is stated as such --
    the validator is not the part of the system that stopped it."""
    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT * FROM other_tenant.payroll", 0.9,
                                   "codet5-small"),
                   fallback=_Refuses(),
                   **BANDS)
    assert result.route is Route.UNAVAILABLE
    assert "unreachable" in result.note


def test_a_valid_but_uncertain_local_answer_stands_when_the_fallback_is_down():
    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT region_name FROM public.regions", 0.2,
                                   "codet5-small"),
                   fallback=_Refuses(),
                   **BANDS)
    assert result.route is Route.LOCAL
    assert result.generator == "codet5-small"


# ---------------------------------------------- the three bands (§5.2) ----

def _band(confidence: float, *, may_ask_back: bool):
    called = []

    class _Counts(_Writes):
        def generate(self, question, schema):
            called.append(1)
            return super().generate(question, schema)

    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT region_name FROM public.regions",
                                   confidence, "codet5-small"),
                   fallback=_Counts("SELECT region_name FROM public.regions", 0.9, "gemma3:4b"),
                   may_ask_back=may_ask_back, **BANDS)
    return result, bool(called)


@pytest.mark.parametrize("confidence, may_ask_back, expected, gemma_ran", [
    (0.63, True, Route.LOCAL, False),        # at HIGH: local
    (0.62, True, Route.CLARIFY, False),      # in the band, readings: ask back
    (0.47, True, Route.CLARIFY, False),      # at LOW, still in the band
    (0.62, False, Route.ESCALATED, True),    # in the band, nothing to ask: Gemma
    (0.46, True, Route.ESCALATED, True),     # below LOW: Gemma, never ask back
])
def test_the_three_bands(confidence, may_ask_back, expected, gemma_ran):
    result, called = _band(confidence, may_ask_back=may_ask_back)
    assert result.route is expected
    assert called is gemma_ran


def test_the_band_never_asks_back_for_a_statement_the_validator_refused():
    result = route("q", "schema", PERMITTED,
                   primary=_Writes("SELECT * FROM other_tenant.payroll", 0.55, "codet5-small"),
                   fallback=_Writes("SELECT region_name FROM public.regions", 0.9, "gemma3:4b"),
                   may_ask_back=True, **BANDS)
    assert result.route is Route.ESCALATED


def test_the_clarifier_finds_two_to_four_readings_or_none():
    from core import clarifier  # noqa: PLC0415

    ambiguous, plain = "Which was our best month?", "Total sales in November 2025"
    assert 2 <= len(clarifier.readings(ambiguous)) <= 4
    assert clarifier.readings(plain) == []
