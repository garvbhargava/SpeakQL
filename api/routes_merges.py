"""Corrections, undo and the merge queue (§7, §10.5).

The asymmetry this file implements, stated plainly because it is the whole
design: **an owner's correction writes the real table immediately; a member's
goes to their overlay and waits.**

That is not a permission gradient for its own sake. A member's answers use
their own pending value from the moment they enter it, and nobody else's
answers change at all — which is what protects the numbers other people quote
while still letting the person who spotted the gap fix it where they stand.

Every warehouse engine here comes from `engines.tenants`, built from the
connection the correction is about. An owner's write therefore lands in their
own warehouse and cannot land in anybody else's.

Each correction and undo writes one query_log row with mode = 'correct'
(§12.1), whatever its outcome, in a session of its own so that a refusal's
rollback does not take it away.

**One order for every write (§7.5).** A correction changes a hosted database
but its record lives in speakql_meta, and the two cannot commit as one. So:
make every hosted change without committing (`_held`), write the record and
commit it (the decision), then commit the hosted transactions (`_decide`).
If the process stops in between, the startup repair applies what the record
holds (core/repair.py).
"""

from __future__ import annotations

import logging
from contextlib import contextmanager

from fastapi import APIRouter, Request, status
from sqlalchemy import select, text

from api import schemas
from app.deps import EnginesDep, LimiterDep, MailerDep, PrincipalDep, SessionDep
from app.errors import ApiError
from app.object_access import resolve_merge_request, resolve_own_change
from app.ratelimit import Limited
from app.rbac import Action, Denied, require, resolve_connection
from core import merge as merge_core
from core import repair as repair_core
from core.edit_validator import (
    EditContext, EditRequest, _safe_identifier, assert_single_row,
    compose_conditional_update, compose_update, validate_edit,
)
from db.edits_engine import sync_rows_on
from db.entities import (
    Connection, EditableTable, MemberEdit, MergeRequest, Person, SchemaColumn,
)
from db.tenant_engine import WriteNotSupported
from logs import edit_log, query_log
from logs.query_log import Outcome

log = logging.getLogger("speakql.merges")

router_api = APIRouter(prefix="/api", tags=["corrections"])

EDIT_LAYER = 4   # §6: the edit validator is safety layer 4


@router_api.post("/rows/correct", response_model=schemas.CorrectOut)
def correct(body: schemas.CorrectIn, request: Request, principal: PrincipalDep,
            session: SessionDep, engines: EnginesDep, limiter: LimiterDep,
            mailer: MailerDep) -> schemas.CorrectOut:
    """One entry point for both paths. Where the write lands is the only
    difference, and the validator runs identically for both."""
    schema_name, table_name = _split_table(body.table)
    pk_value = str(body.pk_value)
    after = None if body.value is None else str(body.value)

    with _logged(request, principal, body.connection_id,
                 f"correct {body.table}.{body.column} where "
                 f"{body.pk_column} = {pk_value}") as entry:
        _limit(limiter, principal, entry)
        granted = resolve_connection(session, principal, body.connection_id)
        require(Action.CORRECT_VALUE, principal, granted)
        connection = granted.connection

        # A registered external database is read-only by construction; refuse
        # before validating anything, with the reason stated.
        try:
            write_engine = engines.tenants.write(connection)
            edits_engine = engines.tenants.edits(connection)
        except WriteNotSupported as exc:
            entry.outcome, entry.refused_by = Outcome.BLOCKED, str(exc)
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc),
                           code="edit_refused", rule=str(exc), layer=EDIT_LAYER) from exc

        edit = EditRequest(
            connection_id=connection.id, schema_name=schema_name,
            table_name=table_name, pk_column=body.pk_column, pk_value=pk_value,
            column_name=body.column, after_value=after, note=body.note,
        )
        _validate(session, granted, principal, edit, entry)

        read_engine = engines.tenants.read(connection)

        # --- the owner path: straight to the real table --------------------
        if principal.is_owner:
            statement, params = compose_update(edit)
            entry.generated_sql = statement
            with _held(write_engine) as conn:
                # §7.2 step 2: the row is read FOR UPDATE first, which locks it
                # and gives the exact before value for edit_log.
                before = _lock_cell(conn, edit)
                result = conn.execute(text(statement), params)
                single = assert_single_row(result.rowcount)
                if not single.allowed:
                    # rolls back on the way out
                    entry.outcome, entry.refused_by = Outcome.BLOCKED, single.reason
                    raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                   single.reason, code="edit_refused",
                                   rule=single.refusal.value, layer=EDIT_LAYER)
                row = edit_log.write(session, edit_log.Change(
                    person_id=principal.person_id, connection_id=connection.id,
                    schema_name=schema_name, table_name=table_name,
                    pk_column=body.pk_column, pk_value=pk_value,
                    column_name=body.column, before_value=before,
                    after_value=after, note=body.note,
                ))
                _decide(session, engines, conn)

            written = _read_row(read_engine, edit)
            entry.outcome = Outcome.ANSWERED
            return schemas.CorrectOut(row=written, mode="applied",
                                      edit_id=row.id, recalculated=True)

        # --- the member path: their overlay, and a merge request -----------
        # The before value is read under speakql_ro when the correction is
        # made (§7.3 step 3), with the row as it really is; the member's
        # pending value goes over it below.
        before = merge_core.read_current_value(read_engine, _as_member_edit(edit))
        row = _read_row(read_engine, edit)

        # A newer proposal for the same cell replaces the older one rather
        # than stacking behind it: the member changed their mind, and the
        # owner should decide on what they now propose.
        _supersede_open_edit(session, principal.person_id, edit)

        pending = MemberEdit(
            person_id=principal.person_id, connection_id=connection.id,
            schema_name=schema_name, table_name=table_name,
            pk_column=body.pk_column, pk_value=pk_value,
            column_name=body.column, before_value=before,
            after_value=after or "", note=body.note,
        )
        session.add(pending)
        session.flush()

        merge = MergeRequest(member_edit_id=pending.id, state="open")
        session.add(merge)
        session.flush()

        # Their own answers use it from this moment on: the overlay, held,
        # then the record, then the overlay committed (§7.5).
        with _held(edits_engine) as overlay:
            _sync_overlay(session, overlay, principal.person_id, connection.id,
                          table_name)
            _decide(session, engines, overlay)

        owner = session.scalar(select(Person).where(
            Person.org_id == principal.org_id, Person.product_role == "owner"
        ))
        if owner is not None:
            mailer.queue_merge_notice(
                owner.id, owner.email,
                f"{table_name}.{body.column} ({body.pk_column}={pk_value}) -> {after}",
            )

        entry.outcome = Outcome.ANSWERED
        entry.used_pending = True
        # The row as this member now sees it: their pending value over the
        # real one. Nobody else's view of it changed.
        if row:
            row[body.column] = after
        return schemas.CorrectOut(row=row, mode="pending", merge_id=merge.id,
                                  recalculated=True)


@router_api.post("/rows/undo", response_model=schemas.UndoOut)
def undo(body: schemas.UndoIn, request: Request, principal: PrincipalDep,
         session: SessionDep, engines: EnginesDep,
         limiter: LimiterDep) -> schemas.UndoOut:
    """An owner reverses their own correction (§10.5, §12.4).

    A second correction, back to the recorded before value -- never a
    deletion: both rows stay in edit_log, the second pointing at the first.
    If the cell has changed since the correction, nothing is written and the
    answer is 409 with the live value: undoing would destroy the newer one.
    """
    with _logged(request, principal, None, f"undo edit {body.edit_id}") as entry:
        _limit(limiter, principal, entry)
        if not principal.is_owner:
            raise Denied("only an owner can undo a correction; a member's waits "
                         "for the owner instead")
        original = resolve_own_change(session, principal, body.edit_id)
        entry.connection_id = original.connection_id
        granted = resolve_connection(session, principal, original.connection_id)
        connection = granted.connection
        try:
            write_engine = engines.tenants.write(connection)
        except WriteNotSupported as exc:
            entry.outcome, entry.refused_by = Outcome.BLOCKED, str(exc)
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc),
                           code="edit_refused", rule=str(exc), layer=EDIT_LAYER) from exc

        edit = EditRequest(
            connection_id=connection.id, schema_name=original.schema_name,
            table_name=original.table_name, pk_column=original.pk_column,
            pk_value=original.pk_value, column_name=original.column_name,
            after_value=original.before_value, note=body.note,
        )
        _validate(session, granted, principal, edit, entry)

        # §7.2 step 5: back to the before value only if the cell still holds
        # what the correction wrote -- the check and the write in one
        # statement, the same check a merge uses (§7.4).
        entry.generated_sql, _ = compose_conditional_update(edit, original.after_value)
        read_engine = engines.tenants.read(connection)
        with _held(write_engine) as conn:
            if not merge_core.write_if_unchanged(conn, edit, original.after_value):
                live = merge_core.read_current_value(read_engine, _as_member_edit(edit))
                entry.outcome, entry.refused_by = Outcome.BLOCKED, "the cell moved"
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "this cell has changed since the correction, so undoing it "
                    "would destroy the newer value. Nothing was written.",
                    code="moved", live_value=live,
                )
            row = edit_log.write(session, edit_log.Change(
                person_id=principal.person_id, connection_id=connection.id,
                schema_name=original.schema_name, table_name=original.table_name,
                pk_column=original.pk_column, pk_value=original.pk_value,
                column_name=original.column_name,
                before_value=original.after_value, after_value=original.before_value,
                note=body.note or "undo", undo_of=original.id,
            ))
            _decide(session, engines, conn)

        restored = _read_row(read_engine, edit)
        entry.outcome = Outcome.ANSWERED
        return schemas.UndoOut(row=restored, edit_id=row.id, recalculated=True)


@router_api.get("/merges", response_model=list[schemas.MergeItem])
def list_merges(principal: PrincipalDep, session: SessionDep,
                engines: EnginesDep) -> list[schemas.MergeItem]:
    """An owner sees their organisation's queue; a member sees their own.

    An owner has nothing pending, ever, because their writes already landed.
    `live` is the cell as it is now, read for the requests still undecided.
    """
    query = (
        select(MergeRequest, MemberEdit, Person)
        .join(MemberEdit, MemberEdit.id == MergeRequest.member_edit_id)
        .join(Person, Person.id == MemberEdit.person_id)
        .order_by(MergeRequest.created_at.desc(), MergeRequest.id.desc())
    )
    if principal.is_owner:
        connection_ids = [
            c.id for c in session.scalars(
                select(Connection).where(Connection.org_id == principal.org_id)
            )
        ]
        query = query.where(MemberEdit.connection_id.in_(connection_ids or [-1]))
    else:
        query = query.where(MemberEdit.person_id == principal.person_id)

    out: list[schemas.MergeItem] = []
    for request_row, edit, person in session.execute(query).all():
        live = None
        connection = session.get(Connection, edit.connection_id)
        if request_row.state in ("open", "stale"):
            try:
                live = merge_core.read_current_value(
                    engines.tenants.read(connection), edit)
            except Exception:  # noqa: BLE001 - a listing must not fail on one row
                live = None
        out.append(_merge_item(request_row, edit, person, live, connection))
    return out


@router_api.post("/merges/{merge_id}/resolve", response_model=schemas.ResolveOut)
def resolve(merge_id: int, body: schemas.ResolveIn, principal: PrincipalDep,
            session: SessionDep, engines: EnginesDep,
            mailer: MailerDep) -> schemas.ResolveOut:
    """Approve, reject, or apply anyway (§10.5).

    A request whose row moved goes stale and the answer is 409 with the live
    value. apply_anyway is allowed only on a stale request: it raises a new
    request against the live value the owner was shown (`live_value`,
    decision D16) and approves it in the owner's name with the same
    one-statement check, so the decision is recorded against what was really
    on the row. If the row has moved again since, it goes stale again.
    """
    require(Action.APPROVE_MERGE, principal)
    request_row = resolve_merge_request(session, principal, merge_id)
    edit = session.get(MemberEdit, request_row.member_edit_id)
    connection = session.get(Connection, edit.connection_id) if edit else None
    if edit is None or connection is None or connection.org_id != principal.org_id:
        raise Denied("no such item, or it is not yours")

    try:
        write_engine = engines.tenants.write(connection)
        edits_engine = engines.tenants.edits(connection)
    except WriteNotSupported as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc),
                       code="edit_refused", rule=str(exc), layer=EDIT_LAYER) from exc
    read_engine = engines.tenants.read(connection)

    original = request_row
    with _held(write_engine) as conn, _held(edits_engine) as overlay:
        if body.decision == "apply_anyway":
            if request_row.state != "stale":
                raise ApiError(status.HTTP_400_BAD_REQUEST,
                               f"apply anyway is for a stale request; this one is "
                               f"{request_row.state}", code="not_stale")
            if "live_value" not in body.model_fields_set:
                raise ApiError(status.HTTP_400_BAD_REQUEST,
                               "apply anyway needs live_value: the value you were "
                               "shown as the row's current value",
                               code="live_value_required")
            fresh = merge_core.reraise_against_shown(session, edit, body.live_value)
            request_row, edit = fresh, session.get(MemberEdit, fresh.member_edit_id)
            result = merge_core.approve(
                session, conn, read_engine, request_row, edit,
                decided_by=principal.person_id, org_id=principal.org_id,
            )
            if result.outcome is merge_core.MergeOutcome.MERGED:
                # The member's original proposal is what was applied.
                original.state = "merged"
                original.decided_by = principal.person_id
                original.decided_at = request_row.decided_at
                session.flush()
        elif body.decision == "approve":
            if request_row.state != "open":
                raise ApiError(status.HTTP_400_BAD_REQUEST,
                               f"this request is already {request_row.state}",
                               code="not_open")
            result = merge_core.approve(
                session, conn, read_engine, request_row, edit,
                decided_by=principal.person_id, org_id=principal.org_id,
            )
        else:
            result = merge_core.reject(
                session, request_row, decided_by=principal.person_id,
                org_id=principal.org_id, reason=body.reason,
            )
            if result.outcome is merge_core.MergeOutcome.NOT_FOUND:
                raise ApiError(status.HTTP_400_BAD_REQUEST, result.message,
                               code="not_open")

        # The member's overlay follows the queue: a merged value now comes
        # from the real table and a rejected one is gone; a stale one stays
        # in their own answers until it is decided (§7.3). Held, then the
        # record, then the hosted commits, row first (§7.5).
        _sync_overlay(session, overlay, edit.person_id, connection.id,
                      edit.table_name)
        _decide(session, engines, conn, overlay)

    member = session.get(Person, edit.person_id)
    if member is not None and result.outcome in (merge_core.MergeOutcome.MERGED,
                                                 merge_core.MergeOutcome.REJECTED):
        mailer.send_merge_decision(
            member.email,
            approved=(result.outcome is merge_core.MergeOutcome.MERGED),
            what=f"{edit.table_name}.{edit.column_name}",
            reason=body.reason,
        )

    if result.outcome is merge_core.MergeOutcome.STALE:
        # Already committed: the request IS stale now, and nothing was written.
        raise ApiError(status.HTTP_409_CONFLICT, result.message, code="stale",
                       live_value=result.current_value)

    return schemas.ResolveOut(state=result.outcome.value)  # type: ignore[arg-type]


# ------------------------------------------------------------- internals ----

@contextmanager
def _logged(request: Request, principal, connection_id: int | None, question: str):
    """One query_log row for this correction, mode 'correct', on every path.

    Written in a session of its own: a refusal is raised, the request's
    session rolls back, and a row written there would vanish with it.
    """
    entry = query_log.Entry(
        person_id=principal.person_id, org_id=principal.org_id,
        question=question, outcome=Outcome.FAILED,
        connection_id=connection_id, route="none", mode="correct",
    )
    try:
        yield entry
    except Denied:
        entry.outcome = Outcome.BLOCKED
        entry.refused_by = entry.refused_by or "not permitted"
        raise
    finally:
        factory = request.app.state.sessions
        own = factory()
        try:
            query_log.write(own, entry)
            own.commit()
        except Exception:  # noqa: BLE001 - never lose the answer over the log
            own.rollback()
            log.exception("could not write the query_log row for a correction")
        finally:
            own.close()


def _limit(limiter, principal, entry) -> None:
    """§10.8: 120 corrections and undos per person per hour, shared."""
    decision = limiter.check(principal.person_id, Limited.CORRECT)
    if not decision.allowed:
        entry.outcome = Outcome.RATE_LIMITED
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, decision.message,
                       retry_after=decision.retry_after_seconds)


def _validate(session, granted, principal, edit: EditRequest, entry) -> None:
    """Layer 4. A refusal is 422 naming the rule (§10.7): the system worked
    correctly, it just said no."""
    verdict = validate_edit(edit, _edit_context(session, granted, principal))
    if not verdict.allowed:
        entry.outcome = Outcome.BLOCKED
        entry.refused_by = verdict.reason
        entry.reject_layer = EDIT_LAYER
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, verdict.reason,
                       code="edit_refused", rule=verdict.refusal.value,
                       layer=EDIT_LAYER)


def _read_row(read_engine, edit: EditRequest) -> dict:
    """The row as it is now, read under speakql_ro."""
    schema = _safe_identifier(edit.schema_name)
    table = _safe_identifier(edit.table_name)
    key = _safe_identifier(edit.pk_column)
    with read_engine.connect() as conn:
        cursor = conn.execute(
            text(f'SELECT * FROM "{schema}"."{table}" WHERE "{key}" = :pk'),
            {"pk": edit.pk_value},
        )
        found = cursor.first()
        if found is None:
            return {}
        return {name: schemas.plain(value)
                for name, value in zip(cursor.keys(), found)}


def _split_table(table: str) -> tuple[str, str]:
    """"orders" is public.orders; "org_7.sales" names its schema."""
    schema_name, _, table_name = table.strip().rpartition(".")
    return (schema_name or "public"), table_name


def _as_member_edit(edit: EditRequest) -> MemberEdit:
    return MemberEdit(schema_name=edit.schema_name, table_name=edit.table_name,
                      pk_column=edit.pk_column, pk_value=edit.pk_value,
                      column_name=edit.column_name)


def _merge_item(request_row: MergeRequest, edit: MemberEdit, person: Person | None,
                live: str | None, connection: Connection | None) -> schemas.MergeItem:
    return schemas.MergeItem(
        id=request_row.id,
        table=(edit.table_name if edit.schema_name == "public"
               else f"{edit.schema_name}.{edit.table_name}"),
        row_key=f"{edit.pk_column}={edit.pk_value}",
        before=edit.before_value,
        proposed=edit.after_value,
        live=live,
        note=edit.note,
        member=schemas.MemberRef(id=person.id if person else 0,
                                 email=person.email if person else ""),
        state=request_row.state,  # type: ignore[arg-type]
        raised_at=request_row.created_at,
        # D10, gaps 7 and 8: which cell, in which database, and the decision.
        column=edit.column_name,
        pk_column=edit.pk_column,
        pk_value=edit.pk_value,
        connection_id=edit.connection_id,
        connection_name=connection.name if connection else "",
        reason=request_row.reason,
        decided_at=request_row.decided_at,
    )


def _sync_overlay(session, overlay, person_id: int, connection_id: int,
                  table_name: str) -> None:
    """Make the member's overlay hold exactly their open and stale requests
    (§7.3), on a held connection. Rebuilt from the merge queue, the source of
    truth, rather than patched, so it can never disagree with it."""
    session.flush()
    sync_rows_on(overlay, person_id, table_name,
                 merge_core.overlay_cells(session, person_id, connection_id, table_name))


@contextmanager
def _held(engine):
    """A hosted transaction left open when the block ends: `_decide` commits
    it after the record (§7.5 step 1). Anything that leaves the block
    without that commit rolls it back."""
    conn = engine.connect()
    conn.begin()
    try:
        yield conn
    finally:
        if conn.in_transaction():
            conn.rollback()
        conn.close()


def _between_commits() -> None:
    """Nothing. A test replaces it to stop the process between the record's
    commit and the hosted commit (§14.1, Repair)."""


def _decide(session, engines, *hosted) -> None:
    """§7.5 steps 2 and 3: commit the record -- the decision -- then each
    hosted transaction. A hosted commit that fails after the decision is
    repaired at once for this write; at worst the startup repair does it."""
    session.commit()
    _between_commits()
    for conn in hosted:
        try:
            conn.commit()
        except Exception:  # noqa: BLE001 - the decision stands; repair follows
            log.exception("a hosted commit failed after its record committed; "
                          "repairing now")
            repair_core.run(_sessions_of(session), engines)


def _sessions_of(session):
    """A session factory on the same metadata engine, for the repair."""
    from db.session import SessionFactory  # noqa: PLC0415
    return SessionFactory(session.get_bind())


def _lock_cell(conn, edit: EditRequest) -> str | None:
    """The cell's value, with its row locked until this transaction ends."""
    schema = _safe_identifier(edit.schema_name)
    table = _safe_identifier(edit.table_name)
    column = _safe_identifier(edit.column_name)
    key = _safe_identifier(edit.pk_column)
    # SQLite (the unit tests' stand-in) has no row locks and no FOR UPDATE.
    lock = " FOR UPDATE" if conn.dialect.name == "postgresql" else ""
    found = conn.execute(
        text(f'SELECT "{column}" FROM "{schema}"."{table}" WHERE "{key}" = :pk{lock}'),
        {"pk": edit.pk_value},
    ).first()
    return None if found is None or found[0] is None else str(found[0])


def _supersede_open_edit(session, person_id: int, request: EditRequest) -> None:
    previous = session.execute(
        select(MergeRequest)
        .join(MemberEdit, MemberEdit.id == MergeRequest.member_edit_id)
        .where(
            MemberEdit.person_id == person_id,
            MemberEdit.connection_id == request.connection_id,
            MemberEdit.table_name == request.table_name,
            MemberEdit.pk_value == str(request.pk_value),
            MemberEdit.column_name == request.column_name,
            MergeRequest.state == "open",
        )
    ).scalars().all()
    for row in previous:
        row.state = "rejected"
    if previous:
        session.flush()


def _edit_context(session, granted, principal) -> EditContext:
    editable: dict[str, str] = {}
    read_only: set[str] = set()
    for row in session.scalars(select(EditableTable).where(
            EditableTable.connection_id == granted.connection.id)):
        key = f"{row.schema_name.lower()}.{row.table_name.lower()}"
        editable[key] = row.pk_column
        if not row.editable:
            read_only.add(key)
    columns: dict[str, dict[str, str]] = {}
    for row in session.scalars(
        select(SchemaColumn).where(SchemaColumn.connection_id == granted.connection.id)
    ):
        key = f"{row.schema_name.lower()}.{row.table_name.lower()}"
        columns.setdefault(key, {})[row.column_name] = row.data_type

    return EditContext(
        editable=editable, columns=columns,
        is_owner=principal.is_owner, db_role=granted.db_role,
        read_only=frozenset(read_only),
    )
