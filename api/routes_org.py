"""Organisation, people and access (§3, §10.2).

Owner-only, all of it. The finer checks still run inside each route; the
dependency is the cheap gate at the door. Every identifier in a path or a
body is checked against the caller's organisation before it is used, with
the same refusal for "not yours" and "does not exist".
"""

from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, status
from sqlalchemy import func, select

from api import schemas
from app.deps import MailerDep, OwnerDep, SessionDep, SettingsDep
from app.errors import ApiError
from app.object_access import resolve_grant, resolve_person
from app.rbac import Denied, RefusedObject, resolve_connection
from auth import invitations
from auth.routes import grants_of, org_out, person_out
from db.tenant_engine import is_hosted
from db.entities import (
    AccessGrant, Connection, EditableTable, Invitation, MemberEdit,
    MergeRequest, Organisation, Person, SchemaColumn,
)
from logs import audit_log

log = logging.getLogger("speakql.org")

router_api = APIRouter(prefix="/api/org", tags=["organisation"])


@router_api.get("", response_model=schemas.OrgSummary)
def get_org(principal: OwnerDep, session: SessionDep) -> schemas.OrgSummary:
    org = session.get(Organisation, principal.org_id)
    if org is None:
        raise Denied("no such organisation")
    people = session.scalar(select(func.count()).select_from(Person)
                            .where(Person.org_id == org.id)) or 0
    databases = session.scalar(select(func.count()).select_from(Connection)
                               .where(Connection.org_id == org.id)) or 0
    open_merges = session.scalar(
        select(func.count()).select_from(MergeRequest)
        .join(MemberEdit, MemberEdit.id == MergeRequest.member_edit_id)
        .join(Connection, Connection.id == MemberEdit.connection_id)
        .where(Connection.org_id == org.id, MergeRequest.state == "open")
    ) or 0
    return schemas.OrgSummary(organisation=org_out(org), database_count=databases,
                              people_count=people, open_merges=open_merges)


@router_api.get("/people", response_model=list[schemas.PersonRow])
def list_people(principal: OwnerDep, session: SessionDep) -> list[schemas.PersonRow]:
    """Scoped by the query, not filtered afterwards.

    A WHERE clause cannot leak a row a serialiser forgot to drop.
    """
    people = session.scalars(
        select(Person).where(Person.org_id == principal.org_id)
        .order_by(Person.created_at.asc(), Person.id.asc())
    ).all()
    return [
        schemas.PersonRow(
            person=person_out(person),
            product_role=person.product_role,  # type: ignore[arg-type]
            state=person.state,
            grants=grants_of(session, person),
        )
        for person in people
    ]


@router_api.post("/invitations", response_model=schemas.InvitationOut,
                 status_code=status.HTTP_201_CREATED)
def invite(body: schemas.InvitationIn, principal: OwnerDep,
           session: SessionDep, settings: SettingsDep,
           mailer: MailerDep) -> schemas.InvitationOut:
    """Single-use, expiring, and it fixes the role and the grants.

    All three matter. A token that could be redeemed twice makes two accounts;
    one that never expires is a credential sitting in an inbox forever; and
    one that did not fix the role would let a redeemer choose to be an owner,
    which is how you get a second owner nobody approved. Redemption is in
    auth/invitations.py.
    """
    org = session.get(Organisation, principal.org_id)
    if org is None:
        raise Denied("no such organisation")

    email = body.email.strip().lower()
    if session.scalar(select(Person).where(func.lower(Person.email) == email)):
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "that address already has an account",
                       code="already_registered")

    # Verify every connection in the grant list belongs to this organisation
    # before writing any of them -- a grant to another tenant's database would
    # be the worst possible thing to create here.
    for grant in body.grants:
        resolve_connection(session, principal, grant.connection_id)

    raw_token, token_hash = invitations.new_token()
    expires = (dt.datetime.now(dt.timezone.utc)
               + dt.timedelta(hours=settings.invite_ttl_hours))
    invitation = Invitation(
        org_id=org.id, email=email, token_hash=token_hash,
        product_role="member",
        grants_json=[g.model_dump() for g in body.grants],
        expires_at=expires,
    )
    session.add(invitation)

    person = Person(email=email, org_id=org.id, product_role="member",
                    state="pending")
    session.add(person)
    session.flush()

    for grant in body.grants:
        session.add(AccessGrant(
            person_id=person.id, connection_id=grant.connection_id,
            db_role=grant.db_role, granted_by=principal.person_id,
        ))

    audit_log.write(session, action=audit_log.Action.PERSON_INVITED,
                    person_id=principal.person_id, org_id=org.id, target=email)
    session.flush()

    mailer.send_invitation(email, org.name, raw_token)

    return schemas.InvitationOut(
        invitation=schemas.InvitationRef(id=invitation.id, email=email,
                                         grants=list(body.grants)),
        expires_at=expires,
    )


@router_api.post("/people/{person_id}/approve", response_model=schemas.ApproveOut)
def approve(person_id: int, principal: OwnerDep,
            session: SessionDep) -> schemas.ApproveOut:
    """The owner decides who is in their company.

    The domain decides which company somebody may join; it does not decide
    that they may. Those are different questions and this is the second one.
    Approving someone already active changes nothing.
    """
    person = resolve_person(session, principal, person_id)
    if person.state != "active":
        person.state = "active"
        audit_log.write(session, action=audit_log.Action.PERSON_APPROVED,
                        person_id=principal.person_id, org_id=principal.org_id,
                        target=person.email)
        session.flush()
    return schemas.ApproveOut(person=person_out(person))


@router_api.post("/grants", response_model=schemas.GrantWrapped)
def set_grant(body: schemas.GrantCreate, principal: OwnerDep,
              session: SessionDep) -> schemas.GrantWrapped:
    """Grant one database, at one database role. Granting again changes the
    role on the same row (one grant per person and database)."""
    person = resolve_person(session, principal, body.person_id)
    connection = resolve_connection(session, principal, body.connection_id).connection

    grant = session.scalar(select(AccessGrant).where(
        AccessGrant.person_id == person.id,
        AccessGrant.connection_id == connection.id,
    ))
    if grant is not None:
        grant.db_role = body.db_role
        grant.revoked_at = None
        grant.granted_by = principal.person_id
    else:
        grant = AccessGrant(person_id=person.id, connection_id=connection.id,
                            db_role=body.db_role, granted_by=principal.person_id)
        session.add(grant)

    audit_log.write(session, action=audit_log.Action.GRANT_ADDED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=f"{person.email}:{connection.name}:{body.db_role}")
    session.flush()
    return schemas.GrantWrapped(grant=schemas.GrantOut(
        id=grant.id, person_id=person.id, connection_id=connection.id,
        connection_name=connection.name, db_role=grant.db_role,  # type: ignore[arg-type]
    ))


@router_api.delete("/grants/{grant_id}", status_code=status.HTTP_204_NO_CONTENT,
                   response_model=None)
def revoke_grant(grant_id: int, principal: OwnerDep, session: SessionDep) -> None:
    """Revoked, not deleted.

    `revoked_at` keeps the history: "who could see this, and until when" is a
    question somebody will eventually have to answer. Revoking twice is a
    no-op.
    """
    grant = resolve_grant(session, principal, grant_id)
    if grant.revoked_at is None:
        grant.revoked_at = dt.datetime.now(dt.timezone.utc)
        audit_log.write(session, action=audit_log.Action.GRANT_REVOKED,
                        person_id=principal.person_id, org_id=principal.org_id,
                        target=f"grant:{grant.id}")
        session.flush()
    return None


@router_api.get("/access", response_model=schemas.AccessOut)
def access(principal: OwnerDep, session: SessionDep) -> schemas.AccessOut:
    """Who can use which database, at which role: people x connections.

    An owner is analyst on every database of their organisation (§3.2)."""
    people = session.scalars(
        select(Person).where(Person.org_id == principal.org_id)
        .order_by(Person.created_at.asc(), Person.id.asc())).all()
    connections = session.scalars(
        select(Connection).where(Connection.org_id == principal.org_id)
        .order_by(Connection.id)).all()
    held = {
        (g.person_id, g.connection_id): g.db_role
        for g in session.scalars(select(AccessGrant).where(
            AccessGrant.revoked_at.is_(None),
            AccessGrant.connection_id.in_([c.id for c in connections] or [-1])))
    }
    grid = [
        ["analyst" if p.product_role == "owner" else held.get((p.id, c.id))
         for c in connections]
        for p in people
    ]
    return schemas.AccessOut(
        people=[person_out(p) for p in people],
        connections=[schemas.ConnectionRef(id=c.id, name=c.name) for c in connections],
        grid=grid,  # type: ignore[arg-type]
    )


@router_api.post("/tables/readonly", response_model=schemas.ReadOnlyOut)
def mark_read_only(body: schemas.ReadOnlyIn, principal: OwnerDep,
                   session: SessionDep) -> schemas.ReadOnlyOut:
    """Close a table to corrections, or open it again (§6.2, §10.2).

    The mark is enforced in core/edit_validator.py, and survives a reindex
    (db/reindex.py). A table without a primary key was never correctable and
    cannot be opened.
    """
    connection = resolve_connection(session, principal, body.connection_id).connection
    schema_name, _, table_name = body.table.rpartition(".")
    schema_name = schema_name or "public"

    known = session.scalar(select(SchemaColumn.id).where(
        SchemaColumn.connection_id == connection.id,
        SchemaColumn.schema_name == schema_name,
        SchemaColumn.table_name == table_name).limit(1))
    if known is None:
        raise Denied("no such table, or it is not yours", refused=RefusedObject(
            principal.person_id, principal.org_id, "table",
            f"{connection.id}:{body.table}"))

    row = session.scalar(select(EditableTable).where(
        EditableTable.connection_id == connection.id,
        EditableTable.schema_name == schema_name,
        EditableTable.table_name == table_name))
    if row is None:
        if not body.read_only:
            raise ApiError(status.HTTP_400_BAD_REQUEST,
                           f"{body.table} has no primary key, so a correction "
                           "could not be pinned to one row",
                           code="no_primary_key")
        return schemas.ReadOnlyOut(table=body.table, editable=False)

    row.editable = not body.read_only
    row.marked_by = principal.person_id if body.read_only else None
    audit_log.write(session, action=audit_log.Action.TABLE_MARKED,
                    person_id=principal.person_id, org_id=principal.org_id,
                    target=f"{connection.name}:{schema_name}.{table_name}",
                    detail={"read_only": body.read_only})
    session.flush()
    # Only a hosted database is ever correctable (§8.1).
    return schemas.ReadOnlyOut(table=body.table,
                               editable=row.editable and is_hosted(connection))
