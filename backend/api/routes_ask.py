"""POST /api/ask -- the twelve steps, end to end, as a stream (§4, §10.6).

    1  deps + rbac            who, and may they
    2  question_handler       layer 1, before anything is generated
    3  context_resolver       make a follow-up self-contained
    4  schema_retriever       which tables
    5  question_handler       ambiguous? ask back, once
    6  sql_generator          candidate SQL
    7  validator              layer 2 -- the AST decides
    8  router                 keep it, or escalate
    9  executor               run it, read-only, under a timeout
    10 visualiser             a chart from the shape
    11 explainer              the sentence, with columns from the registry
    12 query_log              one row, on every path

The answer is Server-Sent Events: one `stage` event per step reached, then
exactly one terminal event -- answer, clarification, blocked, refusal or
error -- then `done`. What can be decided before anything runs (a malformed
body, no session, no grant, a thread that is not theirs, a rate limit, no
generator at all) is answered as a plain HTTP error with the §10.7 envelope,
before the stream opens. Everything after that is an event.

**The generated SQL is never sent** -- not in an event, not in an error, for
no persona and no role (§10.6, v6.1). It is written to query_log.generated_sql
and nowhere else a client can reach. tests/test_no_sql.py holds that line.

Step 12 runs on every path: the log row is written and committed before the
terminal event is sent, and if the client goes away mid-stream it is still
written, on the way out.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import logging
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Iterator

from fastapi import APIRouter, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from api import schemas
from app.deps import (
    GeneratorDep, LimiterDep, LLMDep, PrincipalDep, SessionDep,
)
from app.errors import ApiError
from app.object_access import resolve_message, resolve_thread
from app.ratelimit import Limited
from app.rbac import (
    Action, Denied, GrantedConnection, Principal, RefusedObject,
    permitted_tables, persona_for, require, resolve_connection,
)
from core import clarifier, executor, question_handler, visualiser
from core.context_resolver import resolve as resolve_context
from core.executor import OverlaySpec
from core.explainer import explain
from core.llm_client import LLMClient
from core.router import Route, escalate, route
from core.coverage import missing_measure
from core.schema_retriever import (
    Column, LexicalRetriever, complete_join_paths, context_for, top_similarity,
)
from core.sql_generator import GemmaGenerator
from core.validator import Permitted, null_companion, null_rows, validate
from db.edits_engine import overlay_table_for
from db.entities import (
    Clarification, Connection, EditableTable, MemberEdit, MergeRequest, Message,
    SchemaColumn, Thread,
)
from db.tenant_engine import ConnectionUnavailable, is_hosted
from logs import audit_log, query_log
from logs.query_log import Outcome

log = logging.getLogger("speakql.ask")

# A member's pending cells are those of their requests in these states: they
# are laid over their answers, and marked in them (section 7.3).
PENDING_STATES = ("open", "stale")   # §7.3: the overlay holds both

# How many of an incomplete answer's excluded rows are sent (D10, gap 1);
# `excluded_rows` is always the full count.
INCOMPLETE_ROWS_SHOWN = 100

router_api = APIRouter(prefix="/api", tags=["ask"])

# Step names, so the interface and the log agree on what happened.
STEPS = [
    "Checking what you can see", "Opening the answer", "Reading your last question",
    "Finding the right tables", "Checking it is not ambiguous", "Writing the query",
    "Checking it is safe to run", "Choosing a model", "Running it",
    "Drawing the chart", "Explaining it", "Recording it",
]

# §13.1 CLARIFY_MAX_ROUNDS=1: one clarification, then the answer commits.
CLARIFY_MAX_ROUNDS = 1

_STREAM_DOC = {
    200: {"description": "Server-Sent Events: `stage` events, one terminal "
                         "event, then `done` (§10.6).",
          "content": {"text/event-stream": {}}},
}


# ================================================================ routes ====

@router_api.post("/ask", response_class=StreamingResponse, responses=_STREAM_DOC)
def ask(body: schemas.AskIn, request: Request, principal: PrincipalDep,
        session: SessionDep, limiter: LimiterDep, llm: LLMDep,
        generator: GeneratorDep) -> StreamingResponse:
    """One question in; a stream of the steps and one of five outcomes out."""
    started = monotonic()

    # -- 1. who, and may they (plain HTTP: the stream has not opened) -------
    granted = resolve_connection(session, principal, body.connection_id)
    require(Action.READ_ANY_TABLE if granted.is_analyst else Action.READ_PUBLIC_TABLE,
            principal, granted)
    if body.thread_id is not None:
        # Nobody asks into somebody else's thread.
        resolve_thread(session, principal, body.thread_id)
    persona = persona_for(granted, body.persona)

    entry = query_log.Entry(
        person_id=principal.person_id, org_id=principal.org_id,
        question=body.question, outcome=Outcome.FAILED,
        connection_id=granted.connection.id, route="none", persona=persona,
    )
    _rate_limit(session, limiter, principal, entry)
    _require_a_generator(session, llm, generator, entry)

    # -- 2. open the turn ---------------------------------------------------
    # Written and committed here, before the stream, so that `done` always
    # has a message to name -- whatever happens after.
    thread = (session.get(Thread, body.thread_id) if body.thread_id is not None
              else Thread(person_id=principal.person_id, title=body.question[:120],
                          connection_id=granted.connection.id))
    if thread.connection_id is None:
        # A thread from before this was recorded takes it from its next turn.
        thread.connection_id = granted.connection.id
    if thread.id is None:
        session.add(thread)
        session.flush()
    thread.updated_at = dt.datetime.now(dt.timezone.utc)
    message = Message(thread_id=thread.id, person_id=principal.person_id,
                      question=body.question)
    session.add(message)
    session.commit()

    turn = _Turn(
        person_id=principal.person_id, org_id=principal.org_id,
        product_role=principal.product_role, connection_id=granted.connection.id,
        db_role=granted.db_role, persona=persona, question=body.question,
        message_id=message.id, thread_id=thread.id, started=started,
    )
    return _streaming(request.app.state, turn)


@router_api.post("/ask/{message_id}/clarify", response_class=StreamingResponse,
                 responses=_STREAM_DOC)
def clarify(message_id: int, body: schemas.ClarifyIn, request: Request,
            principal: PrincipalDep, session: SessionDep, llm: LLMDep,
            generator: GeneratorDep) -> StreamingResponse:
    """Answer a clarification; the same turn resumes at step 6 (§4, §10.4).

    One round only. The clarification must belong to this message, be
    unanswered, and the option must be one that was offered -- otherwise
    403, the same as an object that does not exist.
    """
    started = monotonic()
    message = resolve_message(session, principal, message_id)
    asked = session.get(Clarification, body.clarification_id)
    refused = RefusedObject(principal.person_id, principal.org_id, "clarification",
                            f"{body.clarification_id}:{body.option_id}")
    if asked is None or asked.message_id != message.id:
        raise Denied("no such item, or it is not yours", refused=refused)
    if asked.chosen is not None or asked.round > CLARIFY_MAX_ROUNDS:
        raise Denied("this clarification has already been answered", refused=refused)
    option = next((o for o in asked.options if o.get("id") == body.option_id), None)
    if option is None:
        raise Denied("that is not one of the options offered", refused=refused)

    # The grant is checked again: it may have been revoked since the question.
    granted = resolve_connection(session, principal, asked.connection_id)
    require(Action.READ_ANY_TABLE if granted.is_analyst else Action.READ_PUBLIC_TABLE,
            principal, granted)
    persona = persona_for(granted, asked.persona or "workbench")

    entry = query_log.Entry(
        person_id=principal.person_id, org_id=principal.org_id,
        question=message.question, outcome=Outcome.FAILED,
        connection_id=granted.connection.id, route="none", persona=persona,
        clarified=True,
    )
    _require_a_generator(session, llm, generator, entry)

    asked.chosen = option["id"]
    session.commit()

    turn = _Turn(
        person_id=principal.person_id, org_id=principal.org_id,
        product_role=principal.product_role, connection_id=granted.connection.id,
        db_role=granted.db_role, persona=persona, question=message.question,
        message_id=message.id, thread_id=message.thread_id, started=started,
        resumed_from=asked.question or message.question, choice=option,
    )
    return _streaming(request.app.state, turn)


# ======================================================= before the stream ====

def _rate_limit(session, limiter, principal: Principal, entry) -> None:
    """§10.8: 60 per person and 600 per organisation an hour. A refused
    request still writes its query_log row, with route = none -- committed
    here, because the 429 that follows rolls this session back."""
    decision = limiter.check_all((principal.person_id, Limited.ASK),
                                 (principal.org_id, Limited.ASK_ORG))
    if decision.allowed:
        return
    entry.outcome = Outcome.RATE_LIMITED
    query_log.write(session, entry)
    audit_log.write(session, action=audit_log.Action.RATE_LIMITED,
                    person_id=principal.person_id, org_id=principal.org_id)
    session.commit()
    raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, decision.message,
                   retry_after=decision.retry_after_seconds)


def _require_a_generator(session, llm, generator, entry) -> None:
    """No CodeT5 checkpoint and Gemma unreachable: nothing could write a
    query, which is known before anything runs. 503, stated (§10.7)."""
    if generator is not None or isinstance(llm, LLMClient):
        return
    entry.refused_by = "no generator"
    query_log.write(session, entry)
    session.commit()
    raise ApiError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "No generator is available: Model B has no checkpoint and Gemma is "
        "not reachable. Start it with `make up-local && make pull-model`.",
        code="fallback_unavailable",
    )


# ============================================================ the stream ====

@dataclass
class _Turn:
    """What the stream needs, as plain values. The request's session is
    closed by the time the stream runs, so nothing here is an ORM object."""

    person_id: int
    org_id: int
    product_role: str
    connection_id: int
    db_role: str
    persona: str
    question: str
    message_id: int
    thread_id: int
    started: float
    # Set when /clarify resumes a turn at step 6.
    resumed_from: str | None = None
    choice: dict | None = None


@dataclass
class _Run:
    turn: _Turn
    entry: query_log.Entry
    terminal: tuple[str, BaseModel] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _streaming(state, turn: _Turn) -> StreamingResponse:
    return StreamingResponse(
        _stream(state, turn), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _stream(state, turn: _Turn) -> Iterator[str]:
    """Run the pipeline, then record, then say how it ended.

    Its own database session: the request's was closed before the first
    event was sent. Step 12 is guaranteed -- after the pipeline in the normal
    case, and in `finally` if the client disconnected part way.
    """
    session = state.sessions()
    entry = query_log.Entry(
        person_id=turn.person_id, org_id=turn.org_id, question=turn.question,
        outcome=Outcome.FAILED, connection_id=turn.connection_id, route="none",
        persona=turn.persona, clarified=turn.choice is not None,
    )
    run = _Run(turn=turn, entry=entry)
    recorded = False
    try:
        try:
            yield from _pipeline(state, session, run)
        except Exception:  # noqa: BLE001 - reported as an event, never a 500
            session.rollback()
            log.exception("the pipeline failed for message %s", turn.message_id)
            entry.outcome = Outcome.FAILED
            entry.refused_by = entry.refused_by or "server error"
            run.terminal = ("error", schemas.ErrorEvent(
                code="internal", message="something went wrong on our side",
                retryable=True))
        if run.terminal is None:   # a path that set no outcome is a bug
            run.terminal = ("error", schemas.ErrorEvent(
                code="internal", message="something went wrong on our side",
                retryable=True))

        latency = int((monotonic() - turn.started) * 1000)
        entry.latency_ms = latency
        name, payload = run.terminal
        if isinstance(payload, schemas.AnswerEvent):
            payload.seal.latency_ms = latency

        # -- 12. one row, committed BEFORE the outcome is sent --------------
        _record(session, run)
        recorded = True
        yield _event("stage", schemas.StageEvent(step=12, name=STEPS[11]))
        yield _event(name, payload)
        yield _event("done", schemas.DoneEvent(message_id=turn.message_id,
                                               latency_ms=latency,
                                               thread_id=turn.thread_id))
    finally:
        if not recorded:
            # The client went away mid-stream, or recording failed. Step 12
            # runs anyway: an unanswered request is an outcome too.
            try:
                session.rollback()
                entry.refused_by = entry.refused_by or "the stream was closed early"
                entry.latency_ms = int((monotonic() - turn.started) * 1000)
                query_log.write(session, entry)
                session.commit()
            except Exception:  # noqa: BLE001
                log.exception("could not write the query_log row for message %s",
                              turn.message_id)
        session.close()


def _pipeline(state, session, run: _Run) -> Iterator[str]:
    """Steps 2 to 11. Yields a stage event as each step starts, and sets
    run.terminal to the one outcome."""
    turn, entry = run.turn, run.entry
    connection = session.get(Connection, turn.connection_id)
    granted = GrantedConnection(connection, turn.db_role)
    principal = Principal(person_id=turn.person_id, org_id=turn.org_id, email="",
                          product_role=turn.product_role, state="active")
    settings = state.settings

    if turn.choice is None:
        yield _stage(1)
        yield _stage(2)
        # -- 2. layer 1, before generation ----------------------------------
        screening = question_handler.screen(turn.question)
        if not screening.allowed:
            entry.outcome = Outcome.BLOCKED
            entry.refused_by = f"layer 1: {screening.intent.value}"
            entry.reject_layer = 1
            audit_log.write(session, action=audit_log.Action.OBJECT_ACCESS_DENIED,
                            person_id=turn.person_id, org_id=turn.org_id,
                            target=screening.intent.value)
            # Nothing was generated, so there is no statement_kind.
            run.terminal = ("blocked", schemas.BlockedEvent(rule=screening.reason,
                                                            layer=1))
            return

        # -- 3. make a follow-up self-contained -----------------------------
        yield _stage(3)
        # Periods get explicit dates here; "last quarter" counts from this
        # warehouse's own CURRENT_DATE (core/dates.py).
        question = resolve_context(
            turn.question, _recent_questions(session, turn),
            warehouse=lambda: state.engines.tenants.read(granted.connection)).question
        entry.resolved_question = question

        # -- 4. which tables ------------------------------------------------
        yield _stage(4)
        schema = _schema_for(session, state, granted, question, run)
        if schema is None:
            return

        # -- 5. ambiguous? ask back, once -----------------------------------
        yield _stage(5)
        # The clarifier's retrieval trigger (§4.1 step 5).
        options = clarifier.readings(question)
        if options:
            _ask_back(session, turn, entry, run, question, options)
            return
    else:
        # Resumed by /clarify. The chosen reading is folded in and it
        # commits: there is no second round. Retrieval runs again, silently,
        # on the question as it now reads.
        question = clarifier.resolved(turn.resumed_from, turn.choice)
        entry.resolved_question = question
        schema = _schema_for(session, state, granted, question, run)
        if schema is None:
            return

    # -- 6/7/8. generate, validate, route -----------------------------------
    yield _stage(6)
    tables, public_columns, public_only = permitted_tables(session, granted)
    # §6.1: every column a statement names must be one the registry holds for
    # a table this person may read. A viewer's tables are given all their
    # columns here; which of them are public is the validator's next check.
    registry = frozenset(
        f"{c.schema_name}.{c.table_name}.{c.column_name}".lower()
        for c in _registry_columns(session, granted.connection.id)
        if f"{c.schema_name}.{c.table_name}".lower() in tables)
    permitted = Permitted(tables, public_columns, public_only, registry)

    # Model B first when it is loaded, Gemma behind it. Without a
    # checkpoint, Gemma is the only arm (§5.4).
    codet5 = getattr(state, "generator", None)
    llm = getattr(state, "llm", None)
    gemma = GemmaGenerator(llm) if isinstance(llm, LLMClient) else None
    primary = codet5 or gemma
    fallback = gemma if codet5 is not None else None

    routing = route(question, schema, permitted, primary=primary,
                    fallback=fallback, high=settings.confidence_high,
                    low=settings.confidence_low,
                    # The confidence trigger may ask only if nothing was asked
                    # in this turn (§5.2): never on a resumed turn.
                    may_ask_back=turn.choice is None and bool(clarifier.readings(question)))
    yield _stage(7)
    yield _stage(8)

    # query_log keeps CodeT5's confidence whenever CodeT5 ran, even when the
    # question then went to Gemma (§12.1). NULL only when it did not run.
    codet5_name = getattr(codet5, "name", None)
    codet5_attempt = next((a for a in routing.attempts
                           if codet5 is not None and a[0] == codet5_name), None)
    entry.confidence = codet5_attempt[1] if codet5_attempt else None
    entry.generator = routing.generator if routing.candidate else None
    entry.generated_sql = routing.sql or None
    if routing.verdict is not None:
        entry.valid = routing.verdict.allowed

    if routing.route is Route.CLARIFY:
        # The clarifier's confidence trigger (§4.1 step 8): nothing runs.
        _ask_back(session, turn, entry, run, question, clarifier.readings(question))
        return

    if _nothing_to_run(routing, entry, run):
        return

    local = codet5 is not None and routing.generator == codet5_name
    entry.route = "local" if local else "fallback"

    # -- 9. run it ------------------------------------------------------------
    # On THIS connection's warehouse, reached through an engine built from
    # the connection row -- never a shared one. The executor then asks the
    # server which database it is on and refuses a mismatch.
    yield _stage(9)
    engines = state.engines
    final_sql = routing.sql
    overlays = _member_overlays(session, principal, connection)
    try:
        executor.assert_same_organisation(turn.org_id, connection.org_id)
        read_engine = engines.tenants.read(connection)

        def run_sql(sql: str):
            return executor.execute(
                read_engine, sql, permitted, max_rows=settings.max_rows,
                expected_database=engines.tenants.expected_database(connection),
                overlays=overlays,
            )

        try:
            result = run_sql(final_sql)
        except executor.DatabaseRejected as exc:
            if not local or fallback is None:
                raise
            # CodeT5's statement passed the validator and the database still
            # refused it. Not covered by the spec (docs/decisions.md): treated
            # like a statement that failed validation (§5.2) -- Gemma once,
            # validated again, and the seal says it escalated. The database's
            # own words go to this log, never to the client.
            log.warning("the database refused the local query; asking %s once: %s",
                        fallback.name, executor.database_message(exc))
            routing = escalate(question, schema, permitted, fallback=fallback,
                               attempts=routing.attempts)
            entry.generator = routing.generator if routing.candidate else None
            entry.generated_sql = routing.sql or entry.generated_sql
            if routing.verdict is not None:
                entry.valid = routing.verdict.allowed
            if routing.route is Route.UNAVAILABLE:
                raise          # nothing else can be tried: the failure stands
            if _nothing_to_run(routing, entry, run):
                return         # Gemma declined, or its statement was blocked
            local, entry.route = False, "fallback"
            final_sql = routing.sql
            result = run_sql(final_sql)   # refused again: the failure below
    except executor.StatementTimeout as exc:
        entry.outcome, entry.refused_by = Outcome.FAILED, "timeout"
        run.terminal = ("error", schemas.ErrorEvent(code="timeout", message=str(exc),
                                                    retryable=True))
        return
    except executor.ExecutionError as exc:
        # Fixed sentences only (executor._readable): a database error can
        # quote the statement, and that text goes to the log, not here.
        log.warning("the query failed in the database: %s", executor.database_message(exc))
        entry.outcome, entry.refused_by = Outcome.FAILED, "execution"
        run.terminal = ("error", schemas.ErrorEvent(code="execution_failed",
                                                    message=str(exc), retryable=True))
        return
    except ConnectionUnavailable as exc:
        # An external host that stopped passing the address check, or
        # credentials that no longer decrypt. Retrying will not help.
        entry.outcome, entry.refused_by = Outcome.FAILED, "connection"
        run.terminal = ("error", schemas.ErrorEvent(code="connection_unavailable",
                                                    message=str(exc), retryable=False))
        return

    entry.row_count = result.row_count
    entry.used_pending = bool(result.overlay_tables)
    pending = _pending_cells(session, principal, connection) if overlays else {}
    incomplete = _incomplete(session, read_engine, engines, connection, final_sql,
                             permitted, overlays, settings, pending)

    # -- 10. chart ------------------------------------------------------------
    yield _stage(10)
    chart = visualiser.choose(result.columns, result.rows)

    # -- 11. explain ----------------------------------------------------------
    yield _stage(11)
    explanation = explain(
        question, final_sql, result.columns, result.rows,
        source_columns=_source_columns(routing.verdict.tables if routing.verdict else ()),
        client=llm if isinstance(llm, LLMClient) else None,
    )

    entry.outcome = Outcome.ANSWERED
    # Rows, chart and the confidence go to both personas: persona changes
    # what the interface shows, never what the data is (§3.6). Readout hides
    # the chart and the confidence on screen.
    run.terminal = ("answer", schemas.AnswerEvent(
        headline=_headline(result.columns, result.rows),
        rows=_rows(result.columns, result.rows),
        truncated=result.truncated,
        incomplete=incomplete,
        chart=schemas.ChartOut(**chart.as_dict()),
        explanation=explanation.text,
        pending_cells=_mark_pending(result.columns, result.rows, pending),
        seal=schemas.Seal(
            route="local" if local else "fallback",
            # Gemma gives no comparable score: null on a fallback (§5.3).
            confidence=round(routing.confidence, 3) if local else None,
            # CodeT5 ran and the question went to Gemma (§5.2).
            escalated=codet5_attempt is not None and not local,
            latency_ms=0,   # set to the end-to-end figure once known
            row_count=result.row_count,
            used_pending=bool(result.overlay_tables),
            truncated=result.truncated,
        ),
    ))


# ============================================================= internals ====

def _nothing_to_run(routing, entry, run: _Run) -> bool:
    """Set the outcome when routing left no statement to run (§5.2): no
    generator reachable, the generator declined, or layer 2 refused. True
    when one of those happened."""
    if routing.route is Route.UNAVAILABLE:
        # Nothing was refused: there was nothing valid to run, and the
        # fallback could not be asked. Saying "the validator refused this"
        # would be a lie about which part of the system stopped.
        entry.outcome = Outcome.FAILED
        entry.refused_by = "fallback unavailable"
        run.terminal = ("error", schemas.ErrorEvent(
            code="fallback_unavailable",
            message=("No query could be written: Gemma is not reachable, and "
                     "the local model did not produce one that passed the "
                     "safety check."),
            retryable=True))
        return True

    if routing.route is Route.CANNOT_ANSWER:
        entry.outcome = Outcome.REFUSED
        entry.refused_by = "the generator declined"
        run.terminal = ("refusal", schemas.RefusalEvent(
            reason=("The data in this database cannot answer that. This is not "
                    "an error -- the question is fine, the data simply does not "
                    "carry it."),
            would_need="a table holding the thing you asked about"))
        return True

    if routing.route is Route.REFUSED:
        verdict = routing.verdict
        entry.outcome = Outcome.BLOCKED
        entry.reject_layer = 2
        entry.refused_by = f"layer 2: {verdict.reason}" if verdict else "layer 2"
        # The rule and the kind of statement -- never the statement, and
        # never verdict.detail, which can quote it.
        run.terminal = ("blocked", schemas.BlockedEvent(
            rule=(verdict.refusal.value if verdict and verdict.refusal
                  else "the generated statement was refused"),
            layer=2,
            statement_kind=verdict.statement_kind if verdict else None))
        return True

    return False


def _stage(step: int) -> str:
    return _event("stage", schemas.StageEvent(step=step, name=STEPS[step - 1]))


def _event(name: str, payload: BaseModel) -> str:
    """One SSE frame. Optional fields the contract marks `?` are left out
    when empty rather than sent as null; seal.confidence is not optional --
    it is null on a fallback answer, and says so."""
    data = payload.model_dump(mode="json")
    if name == "blocked" and data.get("statement_kind") is None:
        data.pop("statement_kind", None)
    if name == "answer":
        for key in ("incomplete", "chart"):
            if data.get(key) is None:
                data.pop(key, None)
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {name}\ndata: {body}\n\n"


def _record(session, run: _Run) -> None:
    """Step 12: the log row, and the turn as it ended, in one commit."""
    name, payload = run.terminal
    message = session.get(Message, run.turn.message_id)
    if message is not None:
        message.resolved_question = run.entry.resolved_question
        message.answer = {"event": name, "data": payload.model_dump(mode="json")}
        message.latency_ms = run.entry.latency_ms      # what `done` says (D10)
        thread = session.get(Thread, message.thread_id)
        if thread is not None:
            thread.updated_at = dt.datetime.now(dt.timezone.utc)
    query_log.write(session, run.entry)
    session.commit()


def _schema_for(session, state, granted, question: str, run: _Run):
    """Step 4. The schema context the generator sees, or None with a refusal
    set: nothing in this database looks related."""
    columns = _registry_columns(session, granted.connection.id)
    if not columns:
        run.entry.outcome = Outcome.REFUSED
        run.entry.refused_by = "not introspected"
        run.terminal = ("refusal", schemas.RefusalEvent(
            reason="this database has not been indexed yet",
            would_need="its tables indexed: an owner runs `make reindex`"))
        return None
    # A measure no table records (core/coverage.py): refused with the data it
    # would need, before retrieval can find something near enough to it.
    gap = missing_measure(question, columns)
    if gap is not None:
        run.entry.outcome = Outcome.REFUSED
        run.entry.refused_by = f"no data for {gap.term}"
        run.terminal = ("refusal", schemas.RefusalEvent(
            reason=f"nothing in this database records {gap.term}",
            would_need=gap.would_need))
        return None
    retrieved = _retrieve(getattr(state, "retriever", None), question, columns)
    # Nothing relevant (§4.1 step 4): even the best table is far from the
    # question -- the weather, the server's version. Refused here, before a
    # generator can write a confident query about the wrong thing.
    top, floor = top_similarity(retrieved), state.settings.retrieval_min_similarity
    if top is not None and top < floor:
        run.entry.outcome = Outcome.REFUSED
        run.entry.refused_by = f"nothing relevant retrieved: best table {top:.3f} < {floor:.2f}"
        run.terminal = ("refusal", _NOTHING_RELEVANT)
        return None
    # The tables a join has to pass through are added here rather than left
    # to the generator to invent -- see complete_join_paths.
    retrieved = complete_join_paths(retrieved, columns)
    schema = context_for(retrieved, public_only=granted.is_viewer)
    if not schema:
        run.entry.outcome = Outcome.REFUSED
        run.entry.refused_by = "nothing relevant retrieved"
        run.terminal = ("refusal", _NOTHING_RELEVANT)
        return None
    return schema


_NOTHING_RELEVANT = schemas.RefusalEvent(
    reason="nothing in this database looks related to that question",
    would_need=("a table carrying the thing you asked about, or a "
                "column description that names it"))


def _incomplete(session, read_engine, engines, connection, final_sql: str,
                permitted: Permitted, overlays, settings,
                pending: dict) -> schemas.Incomplete | None:
    """How many rows an aggregate left out because its column was empty
    (§4.4 "Incomplete"). The companion statement is built from the answer's
    own statement, validated like any other, and run under the same role,
    on the same database, through the same overlay. If anything about it
    fails, the answer simply carries no `incomplete`."""
    built = null_companion(final_sql)
    if built is None:
        return None
    companion, column = built
    if not validate(companion, permitted).allowed:
        return None
    try:
        counted = executor.execute(
            read_engine, companion, permitted, max_rows=1,
            expected_database=engines.tenants.expected_database(connection),
            overlays=overlays,
        )
    except Exception as exc:  # noqa: BLE001 - the answer stands without it
        log.info("incomplete check skipped: %s", type(exc).__name__)
        return None
    excluded = int(counted.rows[0][0] or 0) if counted.rows else 0
    if excluded <= 0:
        return None
    table, key, rows, cells = _excluded_rows(session, read_engine, engines, connection,
                                             final_sql, column, permitted, overlays,
                                             pending)
    return schemas.Incomplete(excluded_rows=excluded, column=column, table=table,
                              pk_column=key, rows=rows, pending_cells=cells)


def _excluded_rows(session, read_engine, engines, connection, final_sql: str,
                   label: str, permitted: Permitted, overlays, pending: dict):
    """The rows behind the count, themselves, so each missing cell can be
    marked and take a value (section 4.4, 7.1; D10, gap 1): every column of the
    aggregated table the caller may see, key included, in key order, at most
    INCOMPLETE_ROWS_SHOWN. Validated and run like any other statement, under
    the same role and overlay. If anything about it fails, the count stands
    without the rows."""
    table, dot, _ = label.partition(".")
    if not dot or not table:
        return None, None, [], []          # the column's table cannot be told
    names = [c for (c,) in session.execute(
        select(SchemaColumn.column_name).where(
            SchemaColumn.connection_id == connection.id,
            SchemaColumn.schema_name == "public",
            SchemaColumn.table_name == table,
        ).order_by(SchemaColumn.id))]
    if permitted.public_only:
        names = [c for c in names if f"public.{table}.{c}" in permitted.public_columns]
    keyed = session.scalar(select(EditableTable).where(
        EditableTable.connection_id == connection.id,
        EditableTable.schema_name == "public",
        EditableTable.table_name == table))
    key = keyed.pk_column if keyed is not None and keyed.pk_column in names else None
    statement = null_rows(final_sql, names, key, INCOMPLETE_ROWS_SHOWN) if names else None
    if statement is None or not validate(statement, permitted).allowed:
        return table, key, [], []
    try:
        found = executor.execute(
            read_engine, statement, permitted, max_rows=INCOMPLETE_ROWS_SHOWN,
            expected_database=engines.tenants.expected_database(connection),
            overlays=overlays,
        )
    except Exception as exc:  # noqa: BLE001 - the count stands without them
        log.info("incomplete rows skipped: %s", type(exc).__name__)
        return table, key, [], []
    return (table, key, _rows(found.columns, found.rows),
            _mark_pending(found.columns, found.rows, pending))


def _pending_cells(session, principal, connection) -> dict[str, tuple[str, frozenset]]:
    """The caller's own pending cells on this connection, per table: the
    table's key column, and each (key value, column) with a pending value.
    The same requests the overlay is built from (PENDING_STATES)."""
    if principal.is_owner or not is_hosted(connection):
        return {}
    cells: dict[str, tuple[str, set]] = {}
    for table, key, value, column in session.execute(
        select(MemberEdit.table_name, MemberEdit.pk_column, MemberEdit.pk_value,
               MemberEdit.column_name)
        .join(MergeRequest, MergeRequest.member_edit_id == MemberEdit.id)
        .where(MemberEdit.person_id == principal.person_id,
               MemberEdit.connection_id == connection.id,
               MemberEdit.schema_name == "public",
               MergeRequest.state.in_(PENDING_STATES))
    ):
        cells.setdefault(table.lower(), (key, set()))[1].add((str(value), column))
    return {t: (k, frozenset(c)) for t, (k, c) in cells.items()}


def _mark_pending(columns: list[str], rows: list[tuple],
                  pending: dict) -> list[schemas.PendingCell]:
    """Which shown cells hold the caller's own pending value (D10, gap 2).

    A cell can be named only where its row carries the table's key and the
    corrected column by name. Inside an aggregate a pending value cannot be
    traced to one cell; seal.used_pending says it counted."""
    keys = _keys(columns)
    marked: list[schemas.PendingCell] = []
    for key_column, cells in pending.values():
        if key_column not in columns:
            continue
        at = columns.index(key_column)
        corrected = {column for _, column in cells}
        for position, name in enumerate(columns):
            if (name not in corrected or name == key_column
                    or columns.index(name) != position):
                continue
            for index, row in enumerate(rows):
                if (str(row[at]), name) in cells:
                    marked.append(schemas.PendingCell(row=index, column=keys[position]))
    return marked


def _headline(columns: list[str], rows: list[tuple]) -> str:
    """What the answer says first (decision D11).

    One value: that value. One row of one label and one number, in either
    order: "label, number" -- "West, 482,140.00". Anything else: how many
    rows. Numbers keep the scale the database gave them (_figure).
    """
    if len(rows) == 1 and len(columns) == 1:
        value = rows[0][0]
        if value is None:
            return "no value"
        if isinstance(value, bool):
            return "yes" if value else "no"
        if _is_number(value):
            return _figure(value)
        return str(schemas.plain(value))
    if len(rows) == 1 and len(columns) == 2:
        first, second = rows[0]
        for label, number in ((first, second), (second, first)):
            if isinstance(label, str) and label.strip() and _is_number(number):
                return f"{label.strip()}, {_figure(number)}"
    return f"{len(rows):,} row{'s' if len(rows) != 1 else ''}"


def _is_number(value) -> bool:
    return isinstance(value, (int, float, decimal.Decimal)) and not isinstance(value, bool)


def _ask_back(session, turn, entry, run, question: str, readings: list[dict]) -> None:
    """One clarification round (CLARIFY_MAX_ROUNDS = 1): the readings become
    the options, and the turn waits for /clarify to resume it at step 6."""
    # The measure ("by") is kept with the stored options, for the resumed
    # question; the event carries only what §10.6 names.
    options = [{"id": str(i + 1), "label": o["label"], "definition": o["definition"],
                **({"by": o["by"]} if o.get("by") else {})}
               for i, o in enumerate(readings)]
    asked = Clarification(message_id=turn.message_id, options=options, round=1,
                          question=question, connection_id=turn.connection_id,
                          persona=turn.persona)
    session.add(asked)
    session.flush()
    entry.outcome = Outcome.CLARIFIED
    entry.clarified = True
    run.terminal = ("clarification", schemas.ClarificationEvent(
        clarification_id=asked.id,
        options=[schemas.ClarifyOption(id=o["id"], label=o["label"], definition=o["definition"])
                 for o in options]))


def _figure(value) -> str:
    """A number as the headline shows it (D11, D15): an integer whole
    ("1,083"), a database decimal at the scale the database gave it
    ("566,940.00") but never more than two places ("80,991.43" for an
    AVG's long scale), a float to two places. Only the headline is rounded;
    the rows keep their exact values."""
    if isinstance(value, decimal.Decimal):
        if not value.is_finite():
            return str(value)
        places = min(2, max(0, -value.as_tuple().exponent))
        # Half up, as people round: 0.125 reads 0.13.
        value = value.quantize(decimal.Decimal(1).scaleb(-places),
                               rounding=decimal.ROUND_HALF_UP)
        return f"{value:,.{places}f}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return f"{value:,}"


def _rows(columns: list[str], rows: list[tuple]) -> list[dict[str, Any]]:
    """Rows as objects keyed by column name. A name that repeats (two `name`
    columns from a join) is numbered rather than overwritten."""
    keys = _keys(columns)
    return [{k: schemas.plain(v) for k, v in zip(keys, row)} for row in rows]


def _keys(columns: list[str]) -> list[str]:
    """The keys of `rows`: a column name, or name_2 for its second use."""
    keys: list[str] = []
    seen: dict[str, int] = {}
    for name in columns:
        seen[name] = seen.get(name, 0) + 1
        keys.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return keys


def _retrieve(retriever, question: str, columns: list[Column]):
    """Model A when it is loaded, lexical otherwise -- and lexical again if
    the model fails at request time. Retrieval going wrong must degrade the
    answer, never lose the request."""
    if retriever is not None:
        try:
            return retriever.search(question, columns)
        except NotImplementedError:
            pass
        except Exception as exc:  # noqa: BLE001 - a dead model is not a 500
            log.warning("retriever failed, falling back to lexical: %s", exc)
    return LexicalRetriever().search(question, columns)


def _member_overlays(session, principal, connection) -> dict[str, OverlaySpec]:
    """The caller's own pending corrections on this connection, per table.

    Their reads of exactly those tables get their pending cells laid over the
    real ones, so their own answers include their own values. Owners have
    nothing pending -- their corrections land in the real table immediately --
    and nobody's answers ever include somebody else's overlay, because the
    overlay table is named from the caller's own person id.
    """
    if principal.is_owner or not is_hosted(connection):
        return {}

    pending = session.execute(
        select(MemberEdit.table_name, MemberEdit.column_name)
        .join(MergeRequest, MergeRequest.member_edit_id == MemberEdit.id)
        .where(
            MemberEdit.person_id == principal.person_id,
            MemberEdit.connection_id == connection.id,
            MemberEdit.schema_name == "public",
            MergeRequest.state.in_(PENDING_STATES),
        )
    ).all()
    if not pending:
        return {}

    corrected: dict[str, set[str]] = {}
    for table_name, column_name in pending:
        corrected.setdefault(table_name.lower(), set()).add(column_name)

    overlays: dict[str, OverlaySpec] = {}
    for table_name, columns in corrected.items():
        editable = session.scalar(select(EditableTable).where(
            EditableTable.connection_id == connection.id,
            EditableTable.schema_name == "public",
            EditableTable.table_name == table_name,
        ))
        registry = session.execute(
            select(SchemaColumn.column_name, SchemaColumn.data_type)
            .where(
                SchemaColumn.connection_id == connection.id,
                SchemaColumn.schema_name == "public",
                SchemaColumn.table_name == table_name,
            )
            .order_by(SchemaColumn.id)
        ).all()
        if editable is None or not registry:
            continue   # the registry moved underneath; answer from real data
        overlays[table_name] = OverlaySpec(
            overlay_table=overlay_table_for(principal.person_id, table_name),
            pk_column=editable.pk_column,
            columns=tuple((c, t) for c, t in registry),
            corrected=frozenset(columns),
        )
    return overlays


def _registry_columns(session, connection_id: int) -> list[Column]:
    # Ordered by id, the order introspection wrote the columns in. The order
    # is part of what both models see -- the columns in Model A's table text
    # and in Model B's schema -- and training reads the registry in this
    # same order (ml/warehouse.py). Without ORDER BY, Postgres returns rows
    # in whatever order they sit on disk.
    rows = session.scalars(
        select(SchemaColumn)
        .where(SchemaColumn.connection_id == connection_id)
        .order_by(SchemaColumn.id)
    ).all()
    return [
        Column(
            schema_name=r.schema_name, table_name=r.table_name,
            column_name=r.column_name, data_type=r.data_type,
            description=r.description, is_public=r.is_public,
            references_to=r.references_to, is_nullable=r.is_nullable,
        )
        for r in rows
    ]


def _recent_questions(session, turn: _Turn) -> list[str]:
    """The earlier turns of this person's own thread, as each was
    understood, oldest first. Somebody else's history is not context."""
    rows = session.execute(
        select(Message.question, Message.resolved_question)
        .join(Thread, Thread.id == Message.thread_id)
        .where(Message.thread_id == turn.thread_id,
               Thread.person_id == turn.person_id,
               Message.id != turn.message_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    ).all()
    return [resolved or asked for asked, resolved in rows]


def _source_columns(tables: tuple[str, ...]) -> tuple[str, ...]:
    """Names for the explanation, taken from what the validator resolved --
    which came from the registry, not from the model."""
    return tables[:4]
