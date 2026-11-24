"""Threads, schema and feedback — the smaller surfaces (§10.3, §10.4).

Nothing here is complicated. It is collected in one file because splitting
short routers across files makes the tree harder to read, not easier, and
§2.3's rules are about where *safety* lives rather than about file count.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from api import schemas
from app.deps import PrincipalDep, SessionDep
from app.errors import ApiError
from app.object_access import (
    own_threads, resolve_message, resolve_person, resolve_thread,
)
from app.rbac import resolve_connection
from db.entities import EditableTable, Feedback, Message, SchemaColumn

log = logging.getLogger("speakql.misc")

router_api = APIRouter(prefix="/api", tags=["threads and schema"])


# =============================================================== threads ====

@router_api.get("/threads", response_model=list[schemas.ThreadOut])
def list_threads(principal: PrincipalDep, session: SessionDep,
                 person_id: int | None = Query(default=None)) -> list[schemas.ThreadOut]:
    """Own threads, newest turn first. An owner may pass ?person_id= to list
    someone else's in their own organisation (§3.3, §10.4); anyone else
    naming another person is refused."""
    if person_id is not None and person_id != principal.person_id:
        if not principal.is_owner:
            raise ApiError(status.HTTP_403_FORBIDDEN,
                           "only an owner can list someone else's questions",
                           code="forbidden")
        resolve_person(session, principal, person_id)
    return [
        schemas.ThreadOut(id=t.id, title=t.title, updated_at=t.updated_at,
                          connection_id=t.connection_id)
        for t in own_threads(session, principal, person_id)
    ]


@router_api.get("/threads/{thread_id}", response_model=schemas.ThreadDetail)
def thread_detail(thread_id: int, principal: PrincipalDep,
                  session: SessionDep) -> schemas.ThreadDetail:
    """A thread and its turns. Each turn carries the terminal event that was
    shown -- never SQL, which is not stored with a message at all."""
    thread = resolve_thread(session, principal, thread_id, owner_may_read=True)
    rows = session.scalars(
        select(Message).where(Message.thread_id == thread.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    ).all()
    return schemas.ThreadDetail(
        thread=schemas.ThreadOut(id=thread.id, title=thread.title,
                                 updated_at=thread.updated_at,
                                 connection_id=thread.connection_id),
        messages=[
            schemas.MessageOut(id=m.id, question=m.question,
                               resolved_question=m.resolved_question,
                               answer=m.answer, created_at=m.created_at,
                               latency_ms=m.latency_ms)
            for m in rows
        ],
    )


# ================================================================ schema ====

@router_api.get("/schema/{connection_id}", response_model=schemas.SchemaOut)
def schema(connection_id: int, principal: PrincipalDep,
           session: SessionDep) -> schemas.SchemaOut:
    """What this person may see of the schema, at their database role.

    A viewer is shown only the public columns, and only tables that have
    one. Not greyed out -- absent, so the shape of what they cannot see is
    not itself visible.
    """
    granted = resolve_connection(session, principal, connection_id)

    query = select(SchemaColumn).where(SchemaColumn.connection_id == connection_id)
    if granted.is_viewer:
        query = query.where(SchemaColumn.is_public.is_(True))
    rows = session.scalars(query.order_by(SchemaColumn.id)).all()

    # Every table with a single-column primary key has a row here, marked
    # editable or not by its owner; a table without one has none.
    keyed = {
        (r.schema_name, r.table_name): r
        for r in session.scalars(select(EditableTable).where(
            EditableTable.connection_id == connection_id))
    }
    # Uploads are not yet correctable: item 4 of step 5 makes them hosted
    # (gap 6), and this line with it.
    hosted = granted.connection.kind == "internal"

    def why_not(key) -> str | None:
        """Why this table cannot be corrected by this person, or None (D10,
        gap 5). The first reason that applies, most general first."""
        if not hosted:
            return "external"
        if not granted.is_analyst:
            return "viewer"
        if key not in keyed:
            return "no_primary_key"
        if not keyed[key].editable:
            return "read_only"
        return None

    tables: dict[tuple[str, str], list[SchemaColumn]] = {}
    for row in rows:
        tables.setdefault((row.schema_name, row.table_name), []).append(row)

    return schemas.SchemaOut(tables=[
        schemas.SchemaTable(
            name=table if schema_name == "public" else f"{schema_name}.{table}",
            columns=[
                schemas.SchemaColumnOut(name=c.column_name, data_type=c.data_type,
                                        description=c.description,
                                        is_public=c.is_public)
                for c in columns
            ],
            is_public=any(c.is_public for c in columns),
            editable=why_not((schema_name, table)) is None,
            # The key, if the table has one the caller can see (D10, gap 4).
            primary_key=(keyed[(schema_name, table)].pk_column
                         if (schema_name, table) in keyed
                         and keyed[(schema_name, table)].pk_column
                         in {c.column_name for c in columns} else None),
            read_only=((schema_name, table) in keyed
                       and not keyed[(schema_name, table)].editable),
            not_editable_because=why_not((schema_name, table)),
        )
        for (schema_name, table), columns in sorted(tables.items())
    ])


# ============================================================== feedback ====

@router_api.post("/ask/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT,
                 response_model=None)
def rate(message_id: int, body: schemas.FeedbackIn, principal: PrincipalDep,
         session: SessionDep) -> None:
    """Thumbs up or down on one answer, with an optional comment.

    Negatives are exported for a human review step, never used as a
    retraining trigger. A rating tells you where to look; it does not tell you
    what the right answer was, and a model trained on "somebody was annoyed"
    learns the wrong lesson.
    """
    message = resolve_message(session, principal, message_id)
    value = 1 if body.rating == "up" else -1

    existing = session.scalar(select(Feedback).where(
        Feedback.message_id == message.id,
        Feedback.person_id == principal.person_id,
    ))
    if existing is not None:
        existing.rating = value
        existing.comment = body.comment
    else:
        session.add(Feedback(message_id=message.id, person_id=principal.person_id,
                             rating=value, comment=body.comment))
    session.flush()
    return None
