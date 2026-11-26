"""Repair: every hosted database is made to agree with speakql_meta (§7.5).

A correction changes a hosted database, but its record lives in speakql_meta,
and PostgreSQL cannot commit two databases as one transaction. So the record
commits first -- it is the decision -- and the hosted transactions after it.
If the process stops between the two, the record holds a change a hosted
database lacks. This module closes that gap, before the API serves any
traffic (§13.3 step 12), and at once for a single write whose hosted commit
failed while the API kept running.

For the latest edit_log row of each corrected cell:

    the cell holds the after value    nothing to do
    the cell holds the before value   the after value is applied, with the same
                                      one-statement check as a merge (§7.4)
    anything else                     flagged in audit_log for the owner;
                                      nothing is overwritten

and every member's overlay is rebuilt from their open and stale requests.

The sentence to say: a hosted database never keeps a change that speakql_meta
does not record, and repair applies anything speakql_meta records that a
hosted database lacks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import select, text

from core.edit_validator import EditRequest, _safe_identifier
from core.merge import overlay_cells, write_if_unchanged
from db.edits_engine import sync_rows
from db.entities import Connection, MemberEdit
from db.tenant_engine import WriteNotSupported
from logs import audit_log

log = logging.getLogger("speakql.repair")

# The newest record of every corrected cell.
_LATEST = text("""
    SELECT DISTINCT ON (connection_id, schema_name, table_name, pk_value, column_name)
           id, connection_id, schema_name, table_name, pk_column, pk_value,
           column_name, before_value, after_value, person_id
    FROM edit_log
    ORDER BY connection_id, schema_name, table_name, pk_value, column_name, id DESC
""")


@dataclass
class Report:
    applied: list[int] = field(default_factory=list)    # edit_log ids applied
    flagged: list[int] = field(default_factory=list)    # edit_log ids flagged
    overlays: int = 0                                   # overlay tables rebuilt

    def summary(self) -> str:
        return (f"{len(self.applied)} change(s) applied, {len(self.flagged)} "
                f"flagged for the owner, {self.overlays} overlay(s) rebuilt")


def run(sessions, engines) -> Report:
    """The whole repair: every recorded cell, then every overlay."""
    report = Report()
    with sessions() as meta:
        for row in meta.execute(_LATEST).mappings().all():
            outcome = repair_cell(meta, engines, row)
            if outcome == "applied":
                report.applied.append(row["id"])
            elif outcome == "flagged":
                report.flagged.append(row["id"])
        report.overlays = rebuild_overlays(meta, engines)
        meta.commit()
    log.info("repair: %s", report.summary())
    return report


def repair_cell(meta, engines, row) -> str:
    """One cell against its latest record: 'ok', 'applied', 'flagged' or
    'skipped' (a connection that is gone or cannot be written)."""
    connection = meta.get(Connection, row["connection_id"])
    if connection is None:
        return "skipped"
    try:
        write_engine = engines.tenants.write(connection)
    except WriteNotSupported:
        return "skipped"

    if _holds(engines.tenants.read(connection), row, row["after_value"]):
        return "ok"

    request = EditRequest(
        connection_id=connection.id, schema_name=row["schema_name"],
        table_name=row["table_name"], pk_column=row["pk_column"],
        pk_value=str(row["pk_value"]), column_name=row["column_name"],
        after_value=row["after_value"],
    )
    with write_engine.begin() as conn:
        applied = write_if_unchanged(conn, request, row["before_value"])
    target = f"edit:{row['id']}"
    if applied:
        log.warning("repair: applied %s to %s.%s where %s = %s", target,
                    row["table_name"], row["column_name"], row["pk_column"], row["pk_value"])
        audit_log.write(meta, action=audit_log.Action.REPAIR_APPLIED,
                        person_id=row["person_id"], org_id=connection.org_id,
                        target=target)
        return "applied"

    # Neither value: somebody changed the cell outside this record. Say so
    # once, and overwrite nothing.
    already = meta.execute(text(
        "SELECT 1 FROM audit_log WHERE action = :a AND target = :t LIMIT 1"
    ), {"a": audit_log.Action.REPAIR_CONFLICT.value, "t": target}).first()
    if already is None:
        log.warning("repair: %s disagrees with its record; flagged, not changed", target)
        audit_log.write(meta, action=audit_log.Action.REPAIR_CONFLICT,
                        person_id=row["person_id"], org_id=connection.org_id,
                        target=target,
                        detail={"table": row["table_name"], "column": row["column_name"],
                                "key": str(row["pk_value"])})
    return "flagged"


def rebuild_overlays(meta, engines) -> int:
    """Every member's overlay, rebuilt from their open and stale requests,
    for every table they ever corrected (an emptied queue empties it)."""
    rebuilt = 0
    triples = meta.execute(
        select(MemberEdit.person_id, MemberEdit.connection_id, MemberEdit.table_name)
        .distinct()
    ).all()
    for person_id, connection_id, table_name in triples:
        connection = meta.get(Connection, connection_id)
        if connection is None:
            continue
        try:
            edits_engine = engines.tenants.edits(connection)
        except WriteNotSupported:
            continue
        sync_rows(edits_engine, person_id, table_name,
                  overlay_cells(meta, person_id, connection_id, table_name))
        rebuilt += 1
    return rebuilt


def _holds(read_engine, row, value) -> bool:
    """Whether the cell holds `value`, compared by the database."""
    schema = _safe_identifier(row["schema_name"])
    table = _safe_identifier(row["table_name"])
    column = _safe_identifier(row["column_name"])
    key = _safe_identifier(row["pk_column"])
    with read_engine.connect() as conn:
        found = conn.execute(text(
            f'SELECT "{column}" IS NOT DISTINCT FROM :v FROM "{schema}"."{table}" '
            f'WHERE "{key}" = :pk'
        ), {"v": value, "pk": str(row["pk_value"])}).scalar()
    return bool(found)
