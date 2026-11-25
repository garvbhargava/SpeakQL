"""Uploading a file (§8.2, §10.3).

Two routes, because the destination is **always asked and never inferred**:

    POST /api/datasets/preview   read the file, report what would be created
    POST /api/datasets           do it, then reindex

Splitting them is what lets the interface show the uploader the final name
("northwind_dw.q3_shipments"), the column renames and the type fall-backs
*before* anything is created, and refuse a name clash up front.

Where a file goes, the owner chooses (§8.2):

    new        a new hosted database the owner names: speakql_upload_ddl
               creates it as a copy of speakql_template, so it starts with the
               member_edits schema and every grant a hosted database needs,
               and this file becomes its first table
    existing   a hosted database of this organisation, in schema public, so
               questions can join the new table with the tables already there

The table gets a key of its own (`_row_id`), so it can be corrected (§8.1,
gap 6), and speakql_write may update every column but that key (§9.2). A
table name that exists and was not created by an upload is refused; a
re-upload replaces only a table an upload created. Rows are loaded with
COPY, and the database is reindexed before the upload reports success.
"""

from __future__ import annotations

import csv
import io
import logging
from pathlib import PurePath

from fastapi import APIRouter, File, Form, Request, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from api import schemas
from app.deps import EnginesDep, LimiterDep, OwnerDep, SessionDep
from app.errors import ApiError
from app.ratelimit import Limited
from app.rbac import Denied
from core import file_ingest
from db.entities import Connection, UploadedDataset
from db.reindex import reindex
from db.tenant_engine import is_hosted
from logs import audit_log

log = logging.getLogger("speakql.datasets")

router_api = APIRouter(prefix="/api/datasets", tags=["databases"])

MAX_UPLOAD_MB = 25          # §8.2, §13.1 MAX_UPLOAD_SIZE_MB
UPLOAD_ROW_CAP = 500_000    # §8.2, §13.1 UPLOAD_ROW_CAP
# Database names an upload may never take.
_RESERVED_DATABASES = {"postgres", "template0", "template1", "speakql_meta",
                       "speakql_template", "speakql_uploads"}


@router_api.post("/preview", response_model=schemas.PreviewOut)
async def preview_upload(
    request: Request,
    principal: OwnerDep,
    session: SessionDep,
    file: UploadFile = File(...),
    destination: str | None = Form(None),
) -> schemas.PreviewOut:
    """Read the file and say what would happen. Creates nothing, and is not
    rate-limited: §10.8 limits the upload itself. With a destination, it also
    gives the final name and says whether that name would be refused
    (D10, gaps 13 and 14)."""
    raw = await _read_bounded(file)
    suggested, _ = file_ingest.sanitise(PurePath(file.filename or "upload").stem, set())
    try:
        plan = file_ingest.plan(raw, table_name=suggested)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc), code="unreadable_file") from exc

    warnings = list(plan.warnings)      # reported, never silently applied
    refused = None
    if plan.row_estimate > UPLOAD_ROW_CAP:
        refused = f"{plan.row_estimate:,} rows is more than the {UPLOAD_ROW_CAP:,} limit"
    created_object = None
    if destination:
        target = _destination(destination)
        place = _place(request, session, principal, target)
        created_object = place.created_object
        refused = refused or place.refused
    return schemas.PreviewOut(
        columns=[c.name for c in plan.columns],
        inferred_types=[c.data_type for c in plan.columns],
        suggested_name=plan.table_name,
        warnings=warnings,
        row_count=plan.row_estimate,
        created_object=created_object,
        refused=refused,
    )


@router_api.post("", response_model=schemas.DatasetOut,
                 status_code=status.HTTP_201_CREATED)
async def upload(
    request: Request,
    principal: OwnerDep,
    session: SessionDep,
    engines: EnginesDep,
    limiter: LimiterDep,
    file: UploadFile = File(...),
    destination: str = Form(...),
) -> schemas.DatasetOut:
    """Create the table, load the rows, then reindex -- in that order."""
    target = _destination(destination)

    decision = limiter.check(principal.org_id, Limited.UPLOAD)
    if not decision.allowed:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, decision.message,
                       retry_after=decision.retry_after_seconds)

    raw = await _read_bounded(file)
    place = _place(request, session, principal, target)
    if place.refused:
        raise ApiError(status.HTTP_400_BAD_REQUEST, place.refused, code="upload_refused")
    try:
        plan = file_ingest.plan(raw, table_name=place.table)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc), code="unreadable_file") from exc
    if plan.row_estimate > UPLOAD_ROW_CAP:
        raise ApiError(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                       f"{plan.row_estimate:,} rows is more than the "
                       f"{UPLOAD_ROW_CAP:,} limit")

    settings = request.app.state.settings
    created_database = False
    if place.connection is None:
        _create_database(settings, place.database)
        created_database = True
    try:
        loaded = _load(settings, place.database, plan, raw)
    except Exception:
        if created_database:
            _drop_database(settings, place.database)
        raise

    connection = place.connection
    if connection is None:
        connection = Connection(org_id=principal.org_id, name=place.database,
                                kind="uploaded", database_name=place.database)
        session.add(connection)
        session.flush()

    dataset = place.dataset
    if dataset is None:
        dataset = UploadedDataset(connection_id=connection.id, schema_name="public",
                                  table_name=plan.table_name, row_count=loaded,
                                  original_name=file.filename or "upload.csv",
                                  uploaded_by=principal.person_id)
        session.add(dataset)
    else:                               # a re-upload replaced its own table
        dataset.row_count = loaded
        dataset.original_name = file.filename or dataset.original_name
        dataset.uploaded_by = principal.person_id
    session.flush()

    # The table is askable when this response returns -- there is no manual
    # reindex step. Through db/reindex.py, so the owner's public flags and
    # read-only marks on the database's other tables survive.
    engines.tenants.forget(connection.id)
    reindex(session, engines.tenants.read(connection), connection.id,
            only_schemas=("public",))

    audit_log.write(session, action=audit_log.Action.DATASET_UPLOADED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=place.created_object, detail={"rows": loaded})
    session.flush()

    return schemas.DatasetOut(
        dataset=schemas.DatasetRef(
            id=dataset.id, file_name=dataset.original_name,
            connection_id=connection.id, table=plan.table_name,
        ),
        created_object=place.created_object,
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


# ------------------------------------------------------------- internals ----

class _Place:
    """Where an upload would land, decided before anything is created."""

    def __init__(self, database: str, table: str, connection=None, dataset=None,
                 refused: str | None = None) -> None:
        self.database, self.table = database, table
        self.connection, self.dataset, self.refused = connection, dataset, refused

    @property
    def created_object(self) -> str:
        return f"{self.database}.{self.table}"      # D13: "<database>.<table>"


def _destination(raw: str) -> schemas.Destination:
    try:
        return schemas.Destination.model_validate_json(raw)
    except ValidationError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "destination must be JSON: {mode, connection_id?, "
                       "database_name?, table_name}", code="invalid_request") from exc


def _place(request, session, principal, target: schemas.Destination) -> _Place:
    """Resolve the destination and the final name, and say if it is refused."""
    settings = request.app.state.settings
    table, _ = file_ingest.sanitise(target.table_name, set())

    if target.mode == "new":
        if not target.database_name:
            raise ApiError(status.HTTP_400_BAD_REQUEST,
                           "a new database needs a name", code="invalid_request")
        database, _ = file_ingest.sanitise(target.database_name, set())
        if database in _RESERVED_DATABASES or _database_exists(settings, database):
            return _Place(database, table,
                          refused=f"a database called {database} already exists; "
                                  "choose another name, or upload into it as an "
                                  "existing database")
        return _Place(database, table)

    connection = session.get(Connection, target.connection_id or 0)
    if connection is None or connection.org_id != principal.org_id:
        raise Denied("no such database, or it is not yours")
    if not is_hosted(connection):
        return _Place(connection.database_name or connection.name, table,
                      refused="an upload can go only into a database SpeakQL hosts; "
                              "this one is read-only by design")
    database = connection.database_name
    dataset = session.scalar(select(UploadedDataset).where(
        UploadedDataset.connection_id == connection.id,
        UploadedDataset.schema_name == "public",
        UploadedDataset.table_name == table))
    if dataset is None and _table_exists(settings, database, table):
        return _Place(database, table, connection,
                      refused=f"{database} already has a table called {table} that "
                              "was not created by an upload; choose another name")
    return _Place(database, table, connection, dataset)


def _upload_engine(settings, database: str | None = None, **kwargs):
    """The upload role's own login, on one database. Never pooled: an upload
    is rare, and an idle connection would stop a later CREATE DATABASE."""
    url = make_url(settings.uploads_dsn)
    if database:
        url = url.set(database=database)
    return create_engine(url, poolclass=NullPool, future=True, **kwargs)


def _database_exists(settings, database: str) -> bool:
    engine = _upload_engine(settings)
    try:
        with engine.connect() as conn:
            return conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :d"),
                                {"d": database}).first() is not None
    finally:
        engine.dispose()


def _table_exists(settings, database: str, table: str) -> bool:
    engine = _upload_engine(settings, database)
    try:
        with engine.connect() as conn:
            return conn.execute(text(
                "SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = :t"),
                {"t": table}).first() is not None
    finally:
        engine.dispose()


def _create_database(settings, database: str) -> None:
    """A copy of speakql_template (§9.1), owned by the upload role, closed to
    everyone but the hosted roles -- the database-level grants the seeded
    warehouses get from sql/20_warehouse.sql."""
    engine = _upload_engine(settings, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{database}" TEMPLATE speakql_template'))
            conn.execute(text(f'REVOKE ALL ON DATABASE "{database}" FROM PUBLIC'))
            conn.execute(text(f'GRANT CONNECT ON DATABASE "{database}" '
                              "TO speakql_ro, speakql_write, speakql_edits_rw"))
    finally:
        engine.dispose()


def _drop_database(settings, database: str) -> None:
    engine = _upload_engine(settings, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))
    except Exception:  # noqa: BLE001 - the original error is the one to report
        log.exception("could not drop the half-made database %s", database)
    finally:
        engine.dispose()


def _load(settings, database: str, plan, raw: bytes) -> int:
    """Create the table, COPY the rows in, grant the hosted roles, in one
    transaction under the upload role. Returns the number of rows loaded."""
    table = f'"public"."{plan.table_name}"'
    names = [c.name for c in plan.columns]
    types = [c.data_type for c in plan.columns]
    quoted = ", ".join(f'"{n}"' for n in names)
    delimiter, encoding = file_ingest.sniff(raw)
    reader = csv.reader(io.StringIO(raw.decode(encoding.split(" ")[0], errors="replace")),
                        delimiter=delimiter)
    next(reader, None)   # header

    engine = _upload_engine(settings, database)
    loaded = 0
    try:
        with engine.begin() as conn:
            # Only a table an upload created reaches this point with its name
            # taken (`_place` refused every other), so this replaces nothing else.
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
            conn.execute(text(file_ingest.create_table_sql("public", plan)))
            cursor = conn.connection.driver_connection.cursor()
            with cursor.copy(f"COPY {table} ({quoted}) FROM STDIN") as copy:
                for row in reader:
                    copy.write_row([
                        file_ingest.coerce(row[i] if i < len(row) else None, types[i])
                        for i in range(len(names))
                    ])
                    loaded += 1
            cursor.close()
            # §8.2 Register: speakql_write gets SELECT, and UPDATE on every
            # column except the key; speakql_ro reads it (the template's
            # default privileges say the same, for databases made before them).
            conn.execute(text(f"GRANT SELECT ON {table} TO speakql_ro, speakql_write"))
            conn.execute(text(f"GRANT UPDATE ({quoted}) ON {table} TO speakql_write"))
    finally:
        engine.dispose()
    return loaded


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
