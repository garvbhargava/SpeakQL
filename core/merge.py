"""Merging a member's correction, and refusing a stale one (§10.5).

**This was a real bug, not an omission**, and it is worth knowing the shape of
it because a panel will ask.

Revision 4 applied an approved merge to "the row the request names". Consider:

    a member proposes  units: empty -> 42
    somebody else sets units: empty -> 50   (verified, from the manifest)
    the owner approves the merge

and 42 overwrites 50. A verified value is destroyed by an older proposal, and
**both writes look correct in the log** — which is what makes it nasty. There
is no error, no conflict, nothing to notice.

The fix (§7.4): the check and the write are one statement,

    UPDATE <table> SET <col> = :proposed
     WHERE <pk> = :pk AND <col> IS NOT DISTINCT FROM :before

One row updated: the value was still what the member saw, and it is merged.
No row: the row moved, nothing was written, and the request goes **stale** —
a state, not an error. The owner is shown all three values and decides.

Reading the row first and comparing in Python, as Revision 5 did, left a gap:
an owner's edit committed between the read and the write was overwritten.
With one statement the row is locked while it is checked, and a concurrent
edit is waited for and then seen.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from enum import Enum

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.edit_validator import (
    EditRequest, _safe_identifier, assert_single_row, compose_conditional_update,
)
from db.entities import MemberEdit, MergeRequest
from logs import audit_log, edit_log

log = logging.getLogger("speakql.merge")


class MergeOutcome(str, Enum):
    MERGED = "merged"
    REJECTED = "rejected"
    STALE = "stale"
    NOT_FOUND = "not_found"


@dataclass
class MergeResult:
    outcome: MergeOutcome
    message: str
    current_value: str | None = None
    edit_log_id: int | None = None


def read_current_value(engine: Engine, edit: MemberEdit) -> str | None:
    """What the row says *now*, not what it said when the request was raised."""
    schema = _safe_identifier(edit.schema_name)
    table = _safe_identifier(edit.table_name)
    column = _safe_identifier(edit.column_name)
    key = _safe_identifier(edit.pk_column)

    sql = text(
        f'SELECT "{column}" FROM "{schema}"."{table}" WHERE "{key}" = :pk'
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"pk": edit.pk_value}).first()
    if row is None:
        return None
    return None if row[0] is None else str(row[0])


def write_if_unchanged(conn, req: EditRequest, expected: str | None) -> bool:
    """Write `req` only if the cell still holds `expected`, in one statement,
    on an open connection the caller commits (§7.5: after the record).

    True: exactly one row was written. False: the cell had moved (or the row
    is gone) and nothing was written. More than one row cannot happen on a
    primary key; if it ever did, this raises and the caller rolls back.
    """
    statement, params = compose_conditional_update(req, expected)
    result = conn.execute(text(statement), params)
    if result.rowcount > 1:
        single = assert_single_row(result.rowcount)
        raise RuntimeError(f"refusing to write: {single.reason}. Nothing was written.")
    return result.rowcount == 1


def overlay_cells(meta: Session, person_id: int, connection_id: int,
                  table_name: str) -> list[tuple[str, str, str | None]]:
    """A member's pending cells for one table: their open and stale requests
    (§7.3), the newest one for each cell."""
    found = meta.execute(
        select(MemberEdit.pk_value, MemberEdit.column_name, MemberEdit.after_value)
        .join(MergeRequest, MergeRequest.member_edit_id == MemberEdit.id)
        .where(
            MemberEdit.person_id == person_id,
            MemberEdit.connection_id == connection_id,
            MemberEdit.table_name == table_name,
            MergeRequest.state.in_(("open", "stale")),
        )
        .order_by(MemberEdit.id)
    ).all()
    cells: dict[tuple[str, str], str | None] = {}
    for pk_value, column_name, after_value in found:
        cells[(str(pk_value), column_name)] = after_value
    return [(pk, col, val) for (pk, col), val in cells.items()]


def as_request(edit: MemberEdit) -> EditRequest:
    """The member's proposal, as the one write this system can compose."""
    return EditRequest(
        connection_id=edit.connection_id, schema_name=edit.schema_name,
        table_name=edit.table_name, pk_column=edit.pk_column,
        pk_value=str(edit.pk_value), column_name=edit.column_name,
        after_value=edit.after_value, note=edit.note,
    )


def approve(
    meta: Session,
    write_conn,
    read_engine: Engine,
    merge: MergeRequest,
    edit: MemberEdit,
    *,
    decided_by: int,
    org_id: int,
) -> MergeResult:
    """Apply a member's correction to the real table — unless the row moved.

    The write runs on `write_conn`, left uncommitted: the caller records the
    decision in speakql_meta, commits it, and only then commits the hosted
    transaction (§7.5).
    """

    if merge.state != "open":
        return MergeResult(MergeOutcome.NOT_FOUND,
                           f"this request is already {merge.state}")

    # --- check and write, one statement (§7.4) --------------------------------
    if not write_if_unchanged(write_conn, as_request(edit), edit.before_value):
        # Nothing was written. Read what the row says now, for the owner.
        current = read_current_value(read_engine, edit)
        merge.state = "stale"
        merge.decided_at = dt.datetime.now(dt.timezone.utc)
        meta.flush()
        audit_log.write(
            meta, action=audit_log.Action.MERGE_STALE,
            person_id=decided_by, org_id=org_id, target=f"merge:{merge.id}",
            detail={
                "raised_against": edit.before_value,
                "found": current,
                "proposed": edit.after_value,
            },
        )
        return MergeResult(
            MergeOutcome.STALE,
            (
                "This row changed after the correction was proposed, so it was "
                "not applied. Approving it would have destroyed a newer value, "
                "and both writes would have looked correct in the log."
            ),
            current_value=current,
        )

    # Written, not yet committed. The record follows; the caller commits it
    # first (§7.5).
    row = edit_log.write(meta, edit_log.Change(
        person_id=edit.person_id,
        connection_id=edit.connection_id,
        schema_name=edit.schema_name,
        table_name=edit.table_name,
        pk_column=edit.pk_column,
        pk_value=edit.pk_value,
        column_name=edit.column_name,
        before_value=edit.before_value,
        after_value=edit.after_value,
        note=edit.note,
        via_merge_id=merge.id,
    ))

    merge.state = "merged"
    merge.decided_by = decided_by
    merge.decided_at = dt.datetime.now(dt.timezone.utc)
    meta.flush()

    audit_log.write(meta, action=audit_log.Action.MERGE_APPROVED,
                    person_id=decided_by, org_id=org_id,
                    target=f"merge:{merge.id}")

    return MergeResult(
        MergeOutcome.MERGED,
        "Merged. The value is in the real database and everybody sees it now.",
        current_value=edit.after_value,
        edit_log_id=row.id,
    )


def reject(meta: Session, merge: MergeRequest, *, decided_by: int, org_id: int,
           reason: str | None = None) -> MergeResult:
    """Rejected, and the member is told why.

    It is removed from their copy, and the real table never changed. A
    rejection with no explanation is how people stop reporting problems.
    A stale request can be rejected too: it is how an owner who has seen
    all three values closes it without applying anything.
    """
    if merge.state not in ("open", "stale"):
        return MergeResult(MergeOutcome.NOT_FOUND,
                           f"this request is already {merge.state}")

    merge.state = "rejected"
    merge.decided_by = decided_by
    merge.decided_at = dt.datetime.now(dt.timezone.utc)
    merge.reason = reason        # shown to the member (D10, gap 8)
    meta.flush()

    audit_log.write(meta, action=audit_log.Action.MERGE_REJECTED,
                    person_id=decided_by, org_id=org_id,
                    target=f"merge:{merge.id}",
                    detail={"reason": reason} if reason else {})

    return MergeResult(MergeOutcome.REJECTED,
                       "Rejected. It is gone from their copy, and the real "
                       "table never changed.")


def reraise_against_shown(
    meta: Session, edit: MemberEdit, shown: str | None
) -> MergeRequest:
    """Apply anyway (§7.4 step 4, §10.5; decision D16): a fresh request
    against the live value the owner was shown, approved at once by the
    caller with the same one-statement check. If the row has moved again
    since the owner looked, that check finds nothing and the fresh request
    goes stale in turn: nothing is overwritten that the owner did not see.
    """
    fresh_edit = MemberEdit(
        person_id=edit.person_id,
        connection_id=edit.connection_id,
        schema_name=edit.schema_name,
        table_name=edit.table_name,
        pk_column=edit.pk_column,
        pk_value=edit.pk_value,
        column_name=edit.column_name,
        before_value=shown,            # the new baseline: what the owner saw
        after_value=edit.after_value,
        note=(edit.note or "") + " (applied anyway, against the value shown)",
    )
    meta.add(fresh_edit)
    meta.flush()

    fresh = MergeRequest(member_edit_id=fresh_edit.id, state="open")
    meta.add(fresh)
    meta.flush()
    return fresh
