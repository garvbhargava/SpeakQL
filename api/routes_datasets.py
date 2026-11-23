"""Uploading a file (§8.2, §10.3).

Two routes, because the destination is **always asked and never inferred**:

    POST /api/datasets/preview   read the file, report what would be created
    POST /api/datasets           do it, then reindex

Splitting them is what lets the interface show the uploader the table name,
the column renames and the type fall-backs *before* anything is created.
Guessing a destination produced a sprawl of single-table databases nobody
could join across, which is the problem this two-step exists to prevent.

Until step 5 (§8.2's destinations), an upload still lands in the
organisation's own upload area -- schema org_<id> of the shared uploads
database, under its "Uploads" connection. `destination` is accepted in its
§10.3 shape, and anything it names other than that area is refused with 400
rather than silently put somewhere else.
"""

from __future__ import annotations

import csv
import io
import logging
from pathlib import PurePath

from fastapi import APIRouter, File, Form, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import select, text

from api import schemas
from app.deps import EnginesDep, LimiterDep, OwnerDep, SessionDep
from app.errors import ApiError
from app.ratelimit import Limited
from core import file_ingest
from db.entities import Connection, UploadedDataset
from db.reindex import reindex
from logs import audit_log

log = logging.getLogger("speakql.datasets")

router_api = APIRouter(prefix="/api/datasets", tags=["databases"])

MAX_UPLOAD_MB = 50


@router_api.post("/preview", response_model=schemas.PreviewOut)
async def preview_upload(
    principal: OwnerDep,
    file: UploadFile = File(...),
) -> schemas.PreviewOut:
    """Read the file and say what would happen. Creates nothing, and is not
    rate-limited: §10.8 limits the upload itself."""
    raw = await _read_bounded(file)
    suggested, _ = file_ingest.sanitise(PurePath(file.filename or "upload").stem, set())
    try:
        plan = file_ingest.plan(raw, table_name=suggested)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc), code="unreadable_file") from exc
    return schemas.PreviewOut(
        columns=[c.name for c in plan.columns],
        inferred_types=[c.data_type for c in plan.columns],
        suggested_name=plan.table_name,
        # Reported, never silently applied.
        warnings=list(plan.warnings),
    )


@router_api.post("", response_model=schemas.DatasetOut,
                 status_code=status.HTTP_201_CREATED)
async def upload(
    principal: OwnerDep,
    session: SessionDep,
    engines: EnginesDep,
    limiter: LimiterDep,
    file: UploadFile = File(...),
    destination: str = Form(...),
) -> schemas.DatasetOut:
    """Create the table, load the rows, then reindex -- in that order.

    No connection is taken on trust from the form: the only destination
    accepted until step 5 is the caller's own organisation's upload area,
    found or created here, so there is no field through which an upload
    could be pointed elsewhere.
    """
    try:
        target = schemas.Destination.model_validate_json(destination)
    except ValidationError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "destination must be JSON: {mode, connection_id?, "
                       "database_name?, table_name}",
                       code="invalid_request") from exc

    decision = limiter.check(principal.org_id, Limited.UPLOAD)
    if not decision.allowed:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, decision.message,
                       retry_after=decision.retry_after_seconds)

    connection = _uploads_connection(session, principal.org_id)
    if target.mode == "existing" and target.connection_id != connection.id:
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "an upload can go into this organisation's Uploads "
                       "database for now; choose it, or a new database",
                       code="destination_unavailable")

    raw = await _read_bounded(file)
    safe_name, _ = file_ingest.sanitise(target.table_name, set())

    try:
        plan = file_ingest.plan(raw, table_name=safe_name)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc), code="unreadable_file") from exc

    schema = f"org_{principal.org_id}"
    loaded = 0

    # The upload role can CREATE and INSERT inside its own organisation's
    # schema, and nothing anywhere else.
    with engines.uploads.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        conn.execute(text(f'DROP TABLE IF EXISTS "{schema}"."{plan.table_name}"'))
        conn.execute(text(file_ingest.create_table_sql(schema, plan)))

        delimiter, encoding = file_ingest.sniff(raw)
        reader = csv.reader(
            io.StringIO(raw.decode(encoding.split(" ")[0], errors="replace")),
            delimiter=delimiter,
        )
        next(reader, None)   # header

        names = [c.name for c in plan.columns]
        types = [c.data_type for c in plan.columns]
        placeholders = ", ".join(f":{n}" for n in names)
        quoted = ", ".join(f'"{n}"' for n in names)
        insert = text(
            f'INSERT INTO "{schema}"."{plan.table_name}" ({quoted}) '
            f"VALUES ({placeholders})"
        )

        batch: list[dict] = []
        for row in reader:
            values = {
                name: file_ingest.coerce(row[i] if i < len(row) else None, types[i])
                for i, name in enumerate(names)
            }
            batch.append(values)
            if len(batch) >= 500:
                conn.execute(insert, batch)
                loaded += len(batch)
                batch = []
        if batch:
            conn.execute(insert, batch)
            loaded += len(batch)

        # The read role can use this organisation's schema and read this
        # table -- and the validator, checking against this organisation's
        # registry, is what stops it reaching any other organisation's.
        conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO speakql_ro'))
        conn.execute(text(
            f'GRANT SELECT ON "{schema}"."{plan.table_name}" TO speakql_ro'
        ))

    dataset = UploadedDataset(
        connection_id=connection.id,
        original_name=file.filename or "upload.csv",
        schema_name=schema,
        table_name=plan.table_name,
        row_count=loaded,
        uploaded_by=principal.person_id,
    )
    session.add(dataset)
    session.flush()

    # The table is queryable when this response returns -- there is no
    # manual reindex step, and the demonstration script depends on that.
    # Read with this connection's own read engine, and ONLY this
    # organisation's schema: introspecting the whole shared uploads database
    # would put other organisations' table names into this registry. Through
    # db/reindex.py, so the owner's public flags on earlier uploads survive.
    reindex(session, engines.tenants.read(connection), connection.id,
            only_schemas=(schema,))

    audit_log.write(session, action=audit_log.Action.DATASET_UPLOADED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=f"{schema}.{plan.table_name}",
                    detail={"rows": loaded})
    session.flush()

    return schemas.DatasetOut(
        dataset=schemas.DatasetRef(
            id=dataset.id, file_name=dataset.original_name,
            connection_id=connection.id,
            table=f"{schema}.{plan.table_name}",
        ),
        created_object=f"{schema}.{plan.table_name}",
        rows_loaded=loaded,
        type_report=[
            schemas.TypeReportItem(
                column=c.name, original=c.original, data_type=c.data_type,
                renamed=c.renamed, fell_back_to_text=c.fell_back,
            )
            for c in plan.columns
        ],
        reindexed=True,
    )


def _uploads_connection(session, org_id: int) -> Connection:
    """The organisation's upload connection, created the first time it is
    needed. One per organisation; its tables live in schema org_<id>."""
    connection = session.scalar(select(Connection).where(
        Connection.org_id == org_id, Connection.kind == "uploaded"
    ))
    if connection is None:
        connection = Connection(
            org_id=org_id, name="Uploads", kind="uploaded",
            database_name="speakql_uploads",
        )
        session.add(connection)
        session.flush()
    return connection


async def _read_bounded(file: UploadFile) -> bytes:
    """Read with a ceiling. An unbounded read is a memory exhaustion bug
    wearing an upload form."""
    limit = MAX_UPLOAD_MB * 1024 * 1024
    raw = await file.read(limit + 1)
    if len(raw) > limit:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"that file is larger than {MAX_UPLOAD_MB} MB",
        )
    if not raw:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "that file is empty",
                       code="empty_file")
    return raw
