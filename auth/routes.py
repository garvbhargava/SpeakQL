"""Signup and sign-in (§3.4, §3.5, §10.1).

There is no password anywhere in this product. A six-digit code by email at
signup and at every sign-in: ten minutes to finish signing up, five to sign
in, used once.

Signing up has one branch, and the interface asks about it exactly once:

    an invitation                      -> the token fixes the organisation,
                                          the role and the grants
    the domain is already registered   -> join as a member, never asked
    nobody from this domain is here    -> "are you setting this up, or joining?"
    a free-mail address                -> a personal workspace of one

The invitation is checked first, before any domain lookup, which is what lets
it carry a free-mail address into a company without the domain rule ever
being consulted.

Signing in is a separate pair of routes (login/request-otp, login/verify), so
a returning person is never shown a signup hint, and the request route
answers every well-formed address the same way whether or not it has an
account.
"""

from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from api import schemas
from app.deps import (
    LimiterDep, MailerDep, SessionDep, SettingsDep, SignedInDep,
)
from app.errors import ApiError
from app.ratelimit import Limited, RateLimiter
from app.rbac import Unauthenticated, default_persona
from auth import invitations, jwt_handler, otp
from auth.domain_resolver import (
    FreeEmailMode, SignupPath, assert_personal_is_unreachable, domain_of,
    normalise, resolve,
)
from db.entities import AccessGrant, Connection, Organisation, Person
from logs import audit_log

log = logging.getLogger("speakql.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])

WRONG_CODE = "that code is not right"


# ================================================================ signup ====

@router.post("/signup", response_model=schemas.SignupOut,
             response_model_exclude_none=True)
def signup(body: schemas.SignupIn, request: Request, session: SessionDep,
           settings: SettingsDep, mailer: MailerDep,
           limiter: LimiterDep) -> schemas.SignupOut:
    """Say what is about to happen, then send a code.

    The answer is returned *before* the person commits, because the interface
    shows it while they are still typing -- so somebody learns that a personal
    address gets a workspace of its own before they confirm it.
    """
    email = normalise(body.email)
    invitation_id: int | None = None

    if body.invite_token:
        try:
            invitation = invitations.live_invitation(session, body.invite_token, email)
        except invitations.InvitationError as exc:
            raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc),
                           code="invalid_invitation") from exc
        org = session.get(Organisation, invitation.org_id)
        invitation_id = invitation.id
        out = schemas.SignupOut(
            first_user=False, domain=org.domain, organisation=org.name,
            grants=[schemas.GrantIn(**g) for g in (invitation.grants_json or [])],
        )
    else:
        existing = session.scalar(
            select(Person).where(func.lower(Person.email) == email))
        if existing is not None and existing.state != "pending":
            # A returning person signs in; signup is not a second way in.
            # A PENDING person is still joining, so the signup hint for their
            # domain is true for them and they fall through.
            raise ApiError(status.HTTP_400_BAD_REQUEST,
                           "this address already has an account; sign in instead",
                           code="already_registered")
        resolution = resolve(session, email, FreeEmailMode(settings.free_email_mode))
        if resolution.path is SignupPath.REFUSED:
            raise ApiError(status.HTTP_403_FORBIDDEN, resolution.reason,
                           code="signup_refused")
        if resolution.path is SignupPath.INVITE_REQUIRED:
            raise ApiError(status.HTTP_403_FORBIDDEN, resolution.reason,
                           code="invite_required")
        if resolution.path is SignupPath.PERSONAL_WORKSPACE:
            out = schemas.SignupOut(first_user=False, personal=True)
        elif resolution.path is SignupPath.CREATE_COMPANY:
            out = schemas.SignupOut(first_user=True, domain=resolution.domain)
        else:
            out = schemas.SignupOut(
                first_user=False, domain=resolution.domain,
                organisation=(resolution.organisation.name
                              if resolution.organisation else None),
            )

    otp.check_not_locked(session, email)
    _throttle(limiter, email, request)
    issued = otp.issue(session, settings.secret_key, email, otp.SIGNUP,
                       otp.Policy.from_settings(settings),
                       invitation_id=invitation_id)
    mailer.send_code(email, issued.code, purpose=otp.SIGNUP,
                     ttl_seconds=issued.ttl_seconds)
    return out


@router.post("/verify", response_model=schemas.SessionOut)
def verify(body: schemas.VerifyIn, session: SessionDep,
           settings: SettingsDep) -> schemas.SessionOut:
    """Check the signup code, then create, join or redeem.

    The path is decided again here rather than remembered from signup: in
    the ten minutes between, somebody else may have registered the domain.
    """
    email = normalise(body.email)
    otp.check_not_locked(session, email)

    waiting = otp.pending(session, email, otp.SIGNUP)
    resolution = None
    if waiting is not None and waiting.invitation_id is None:
        resolution = resolve(session, email, FreeEmailMode(settings.free_email_mode))
        if resolution.path is SignupPath.CREATE_COMPANY and body.role_choice is None:
            # Asked before the code is spent, so answering costs no attempt.
            raise ApiError(status.HTTP_400_BAD_REQUEST,
                           "say whether you are setting this organisation up or "
                           "joining it", code="role_choice_required")

    code = _check_code(session, settings, email, otp.SIGNUP, body.code)

    if code.invitation_id is not None:
        try:
            person = invitations.redeem(session, code.invitation_id, email)
        except invitations.InvitationError as exc:
            raise ApiError(status.HTTP_400_BAD_REQUEST, str(exc),
                           code="invalid_invitation") from exc
        audit_log.write(session, action=audit_log.Action.INVITATION_REDEEMED,
                        person_id=person.id, org_id=person.org_id, target=email)
    else:
        if resolution is None:
            resolution = resolve(session, email, FreeEmailMode(settings.free_email_mode))
        if resolution.path in (SignupPath.REFUSED, SignupPath.INVITE_REQUIRED):
            raise ApiError(status.HTTP_403_FORBIDDEN, resolution.reason,
                           code="signup_refused")
        person = _land(session, email, resolution.path,
                       as_owner=(body.role_choice == "setting_up"))
    session.flush()
    return _issue_session(session, settings, person)


# ================================================================= login ====

@router.post("/login/request-otp", response_model=schemas.LoginStarted)
def request_login_code(body: schemas.LoginIn, request: Request,
                       session: SessionDep, settings: SettingsDep,
                       mailer: MailerDep, limiter: LimiterDep) -> schemas.LoginStarted:
    """Send a sign-in code to an existing account.

    Every well-formed address gets the same answer, so this route cannot be
    used to learn who has an account. A code is only made and mailed when
    there is an account to sign in to.
    """
    email = normalise(body.email)
    otp.check_not_locked(session, email)
    _throttle(limiter, email, request)

    policy = otp.Policy.from_settings(settings)
    person = session.scalar(select(Person).where(func.lower(Person.email) == email))
    if person is not None and person.state in ("active", "pending"):
        issued = otp.issue(session, settings.secret_key, email, otp.LOGIN, policy)
        mailer.send_code(email, issued.code, purpose=otp.LOGIN,
                         ttl_seconds=issued.ttl_seconds)

    return schemas.LoginStarted(
        sent=True,
        ttl_seconds=int(policy.login_ttl.total_seconds()),
        resend_after=settings.otp_resend_cooldown_seconds,
    )


@router.post("/login/verify", response_model=schemas.SessionOut)
def login_verify(body: schemas.LoginVerifyIn, session: SessionDep,
                 settings: SettingsDep) -> schemas.SessionOut:
    email = normalise(body.email)
    _check_code(session, settings, email, otp.LOGIN, body.code)
    person = session.scalar(select(Person).where(func.lower(Person.email) == email))
    if person is None:
        raise ApiError(status.HTTP_400_BAD_REQUEST, WRONG_CODE, code="wrong_code")
    if person.state == "suspended":
        raise ApiError(status.HTTP_403_FORBIDDEN, "this account has been suspended",
                       code="suspended")
    return _issue_session(session, settings, person)


# ======================================================= session, me ====

@router.post("/refresh", response_model=schemas.RefreshOut)
def refresh(body: schemas.RefreshIn, session: SessionDep,
            settings: SettingsDep) -> schemas.RefreshOut:
    """A new access token for a valid refresh token. The refresh token
    itself is not replaced: it lives REFRESH_TOKEN_DAYS from sign-in."""
    try:
        claims = jwt_handler.decode(settings.secret_key, body.refresh_token,
                                    expect="refresh")
    except jwt_handler.TokenError as exc:
        raise Unauthenticated(str(exc)) from exc

    person = session.get(Person, claims.person_id)
    if person is None or person.state == "suspended" or person.org_id != claims.org_id:
        raise Unauthenticated("this account is no longer active")

    return schemas.RefreshOut(access_token=jwt_handler.issue_access(
        settings.secret_key, person_id=person.id, org_id=person.org_id,
        product_role=person.product_role, email=person.email,
        ttl=dt.timedelta(minutes=settings.access_token_minutes),
    ))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def logout(_principal: SignedInDep) -> None:
    """Tokens are stateless and short-lived; the client discards them.

    Said plainly rather than pretending to revoke something: a 15-minute
    access token cannot be un-issued without a revocation list, and this
    product does not have one. The refresh token is what the client actually
    drops.
    """
    return None


@router.get("/me", response_model=schemas.MeOut)
def me(principal: SignedInDep, session: SessionDep) -> schemas.MeOut:
    """Who is signed in, where, with what -- also while waiting for approval,
    so the interface can say so."""
    person = session.get(Person, principal.person_id)
    org = session.get(Organisation, principal.org_id)
    if person is None or org is None:
        raise Unauthenticated("this account no longer exists")
    return schemas.MeOut(
        person=person_out(person),
        organisation=org_out(org),
        grants=grants_of(session, person),
        persona=default_persona(session, principal),  # type: ignore[arg-type]
    )


# ============================================================= internals ====

def person_out(person: Person) -> schemas.PersonOut:
    return schemas.PersonOut(id=person.id, email=person.email,
                             product_role=person.product_role,  # type: ignore[arg-type]
                             state=person.state)


def org_out(org: Organisation) -> schemas.OrganisationOut:
    return schemas.OrganisationOut(id=org.id, name=org.name,
                                   kind=org.kind,  # type: ignore[arg-type]
                                   domain=org.domain)


def grants_of(session, person: Person) -> list[schemas.GrantOut]:
    """Live grants. An owner holds analyst on every database of their
    organisation without a stored grant (rbac.resolve_connection), and is
    shown so, with id null."""
    connections = list(session.scalars(
        select(Connection).where(Connection.org_id == person.org_id)
        .order_by(Connection.id)))
    if person.product_role == "owner":
        return [schemas.GrantOut(id=None, person_id=person.id, connection_id=c.id,
                                 connection_name=c.name, db_role="analyst")
                for c in connections]
    names = {c.id: c.name for c in connections}
    rows = session.scalars(select(AccessGrant).where(
        AccessGrant.person_id == person.id, AccessGrant.revoked_at.is_(None),
    ).order_by(AccessGrant.id)).all()
    return [schemas.GrantOut(id=g.id, person_id=person.id,
                             connection_id=g.connection_id,
                             connection_name=names[g.connection_id],
                             db_role=g.db_role)  # type: ignore[arg-type]
            for g in rows if g.connection_id in names]


def _check_code(session, settings, email: str, purpose: str, code: str):
    """One attempt at a code. Returns the matched row, or refuses.

    The attempt and lockout counts are committed BEFORE refusing: raising
    rolls this request's transaction back, and the first version lost the
    count with it -- so the lockout, the one control that makes a six-digit
    code defensible, could never fire.
    """
    otp.check_not_locked(session, email)
    checked = otp.check(session, settings.secret_key, email, purpose, code,
                        otp.Policy.from_settings(settings))
    if checked.ok:
        return checked.row
    if checked.locked:
        audit_log.write(session, action=audit_log.Action.OTP_LOCKOUT, target=email)
    session.commit()
    if checked.no_code:
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "ask for a code first, or the code has expired",
                       code="no_code")
    if checked.remaining == 0:
        raise ApiError(status.HTTP_400_BAD_REQUEST,
                       "too many incorrect codes; ask for a new one later",
                       code="wrong_code")
    raise ApiError(status.HTTP_400_BAD_REQUEST,
                   f"{WRONG_CODE}. {checked.remaining} attempt"
                   f"{'s' if checked.remaining != 1 else ''} left",
                   code="wrong_code")


def _throttle(limiter: RateLimiter, email: str, request: Request) -> None:
    """§3.5: a sixty-second resend cooldown per address, then hourly caps
    per address and per network. Without these, signup and login are a free
    service for mailing codes to strangers -- the code is useless to the
    sender, the inbox flood is not."""
    resend = limiter.check(email, Limited.CODE_RESEND)
    if not resend.allowed:
        wait = resend.retry_after_seconds
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS,
                       f"a code was sent less than a minute ago. Wait {wait} "
                       "seconds before asking for another.",
                       code="resend_too_soon", retry_after=wait)

    # The socket's address, never X-Forwarded-For: that header is whatever the
    # caller typed. Behind a trusted proxy, uvicorn's --proxy-headers is the
    # place to change this, not here.
    network = request.client.host if request.client else "unknown"
    for key, what in ((network, Limited.CODE_PER_IP),
                      (email, Limited.CODE_PER_ADDRESS)):
        decision = limiter.check(key, what)
        if not decision.allowed:
            raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, decision.message,
                           retry_after=decision.retry_after_seconds)


def _land(session, email: str, path: SignupPath, *, as_owner: bool) -> Person:
    """Create or join, according to the path."""
    existing = session.scalar(select(Person).where(func.lower(Person.email) == email))
    if existing is not None:
        return existing

    if path is SignupPath.PERSONAL_WORKSPACE:
        # domain stays NULL. That null is the isolation guarantee.
        org = Organisation(name=email, kind="personal", domain=None)
        session.add(org)
        session.flush()
        assert_personal_is_unreachable(org)
        person = Person(email=email, org_id=org.id, product_role="owner",
                        state="active")
        session.add(person)
        session.flush()
        audit_log.write(session, action=audit_log.Action.ORG_CREATED,
                        person_id=person.id, org_id=org.id,
                        target="personal workspace")
        return person

    domain = domain_of(email)

    if path is SignupPath.CREATE_COMPANY and as_owner:
        org = Organisation(name=_company_name(domain), kind="company", domain=domain)
        session.add(org)
        session.flush()
        person = Person(email=email, org_id=org.id, product_role="owner",
                        state="active")
        session.add(person)
        session.flush()
        audit_log.write(session, action=audit_log.Action.ORG_CREATED,
                        person_id=person.id, org_id=org.id, target=domain)
        return person

    org = session.scalar(
        select(Organisation).where(
            func.lower(Organisation.domain) == domain, Organisation.kind == "company"
        )
    )
    if org is None:
        # "Joining" a domain nobody has registered. An invitation is issued BY
        # an organisation, and none exists -- so this is a dead end by
        # construction rather than a greyed-out button.
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "There is no organisation to join. An invitation is issued by an "
            "organisation, and nobody from this domain has registered one.",
            code="nothing_to_join",
        )

    # A member joins pending, and the owner approves. The owner decides who is
    # in their company; the domain only decides which company.
    person = Person(email=email, org_id=org.id, product_role="member",
                    state="pending")
    session.add(person)
    session.flush()
    return person


def _issue_session(session, settings, person: Person) -> schemas.SessionOut:
    common = dict(person_id=person.id, org_id=person.org_id,
                  product_role=person.product_role, email=person.email)
    org = session.get(Organisation, person.org_id)
    return schemas.SessionOut(
        access_token=jwt_handler.issue_access(
            settings.secret_key, **common,
            ttl=dt.timedelta(minutes=settings.access_token_minutes)),
        refresh_token=jwt_handler.issue_refresh(
            settings.secret_key, **common,
            ttl=dt.timedelta(days=settings.refresh_token_days)),
        person=person_out(person),
        organisation=org_out(org),
    )


def _company_name(domain: str) -> str:
    stem = domain.split(".")[0].replace("-", " ").replace("_", " ")
    return stem.title()
