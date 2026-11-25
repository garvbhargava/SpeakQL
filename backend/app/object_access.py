"""Question 4: is every id in this request theirs to name? (§6.1)

New in Revision 5, and the check most projects forget.

Grants answer *may this person use this database*. They do not answer *is this
particular message, thread or merge request theirs*. Without this module,
somebody who legitimately holds a grant can paste another person's
`message_id` into an export URL and read an answer that was never theirs --
inside the same organisation, so no tenant check catches it.

Two rules, and the second is the one that matters:

    1. Every identifier is resolved to its owning person and organisation
       before it is used.
    2. A guessed identifier is **indistinguishable** from one that does not
       exist. Same status, same message, same timing characteristics.

If a missing row returned 404 and a forbidden one returned 403, the pair of
responses is an oracle: iterate the integers and you have mapped the system.
"""

from __future__ import annotations

from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.rbac import Denied, Principal, RefusedObject
from db.entities import (
    AccessGrant, Connection, EditLog, Feedback, MemberEdit, MergeRequest,
    Message, Person, Thread, UploadedDataset,
)

T = TypeVar("T")

# One sentence for every failure on this path. Never say which of the two it
# was -- that is the whole point.
_SAME_ANSWER = "no such item, or it is not yours"


def _deny(principal: Principal, object_type: str, identifier) -> Denied:
    """The refusal, carrying what was reached for. app/main.py writes the
    audit row (§12.4: "every refused object check with the identifier
    tried") in a session of its own, so the rollback of this request does
    not take it away."""
    return Denied(_SAME_ANSWER, refused=RefusedObject(
        principal.person_id, principal.org_id, object_type, str(identifier)))


def _in_organisation(session: Session, principal: Principal, person_id: int) -> bool:
    person = session.get(Person, person_id)
    return person is not None and person.org_id == principal.org_id


def resolve_thread(session: Session, principal: Principal, thread_id: int,
                   *, owner_may_read: bool = False) -> Thread:
    """A thread is its asker's. With owner_may_read, an owner may also open
    a thread of someone in their own organisation (§3.3 "See other people's
    questions: own organisation only"); nobody may ask INTO someone else's
    thread, so POST /api/ask never passes it."""
    thread = session.get(Thread, thread_id)
    if thread is not None:
        if thread.person_id == principal.person_id:
            return thread
        if (owner_may_read and principal.is_owner
                and _in_organisation(session, principal, thread.person_id)):
            return thread
    raise _deny(principal, "thread", thread_id)


def resolve_message(session: Session, principal: Principal, message_id: int) -> Message:
    """A message belongs to the person who asked it. Rating it, or answering
    its clarification, is theirs alone."""
    message = session.get(Message, message_id)
    if message is None or message.person_id != principal.person_id:
        raise _deny(principal, "message", message_id)
    return message


def resolve_merge_request(
    session: Session, principal: Principal, merge_id: int
) -> MergeRequest:
    """Visible to the member who raised it and to the owner who must decide.

    The owner check goes through the organisation rather than through the
    merge request, so an owner cannot reach another company's queue by id.
    """
    merge = session.get(MergeRequest, merge_id)
    edit = session.get(MemberEdit, merge.member_edit_id) if merge else None
    if merge is not None and edit is not None:
        if edit.person_id == principal.person_id:
            return merge
        if principal.is_owner:
            connection = session.get(Connection, edit.connection_id)
            if connection is not None and connection.org_id == principal.org_id:
                return merge
    raise _deny(principal, "merge", merge_id)


def resolve_member_edit(
    session: Session, principal: Principal, edit_id: int
) -> MemberEdit:
    edit = session.get(MemberEdit, edit_id)
    if edit is not None:
        if edit.person_id == principal.person_id:
            return edit
        if principal.is_owner:
            connection = session.get(Connection, edit.connection_id)
            if connection is not None and connection.org_id == principal.org_id:
                return edit
    raise _deny(principal, "member_edit", edit_id)


def resolve_own_change(session: Session, principal: Principal, edit_id: int) -> EditLog:
    """An edit_log row this person wrote, on their own organisation's
    database: what POST /api/rows/undo may reverse (§10.5 "own edit")."""
    row = session.get(EditLog, edit_id)
    if row is not None and row.person_id == principal.person_id:
        connection = session.get(Connection, row.connection_id)
        if connection is not None and connection.org_id == principal.org_id:
            return row
    raise _deny(principal, "edit", edit_id)


def resolve_grant(session: Session, principal: Principal, grant_id: int) -> AccessGrant:
    """A grant on one of this organisation's databases."""
    grant = session.get(AccessGrant, grant_id)
    if grant is not None:
        connection = session.get(Connection, grant.connection_id)
        if connection is not None and connection.org_id == principal.org_id:
            return grant
    raise _deny(principal, "grant", grant_id)


def resolve_dataset(
    session: Session, principal: Principal, dataset_id: int
) -> UploadedDataset:
    dataset = session.get(UploadedDataset, dataset_id)
    connection = session.get(Connection, dataset.connection_id) if dataset else None
    if connection is None or connection.org_id != principal.org_id:
        raise _deny(principal, "dataset", dataset_id)
    return dataset


def resolve_feedback(session: Session, principal: Principal, feedback_id: int) -> Feedback:
    row = session.get(Feedback, feedback_id)
    if row is None or row.person_id != principal.person_id:
        raise _deny(principal, "feedback", feedback_id)
    return row


def resolve_person(session: Session, principal: Principal, person_id: int) -> Person:
    """Someone in the caller's own organisation."""
    person = session.get(Person, person_id)
    if person is None or person.org_id != principal.org_id:
        raise _deny(principal, "person", person_id)
    return person


def own_threads(session: Session, principal: Principal,
                person_id: int | None = None) -> list[Thread]:
    """Listing is scoped, not filtered after the fact. The query never selects
    a row the caller may not see, so there is no chance of one escaping
    through a serialiser. Newest turn first.

    `person_id` is the owner's `?person_id=` (§10.4); the caller checks it
    names someone in their organisation before passing it."""
    whose = person_id if person_id is not None else principal.person_id
    return list(
        session.scalars(
            select(Thread)
            .where(Thread.person_id == whose)
            .order_by(Thread.updated_at.desc(), Thread.id.desc())
        )
    )
