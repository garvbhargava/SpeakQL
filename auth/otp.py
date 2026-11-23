"""Six-digit codes (§3.5).

There is no password anywhere in this product, which removes a whole class of
failure -- reuse, stuffing, leaked hashes, reset flows. What replaces it has
to be done carefully, because a six-digit code is only a million
possibilities.

The things that make it safe:

    1. The code is generated with `secrets`, never `random`.
    2. Only its hash is stored, so a database read does not yield a code.
    3. Comparison is constant-time, so timing does not leak a prefix.
    4. A code allows five attempts, and five failed codes in a row lock the
       address for fifteen minutes, which turns a million guesses into
       roughly six years of them.
    5. It is deleted on use, and a new code for the same address and
       purpose cancels the old one.

Codes live in `otp_codes` (§11.1), not in the API's memory, so a restart does
not invalidate a code somebody is about to type. The lockout counter lives in
`otp_attempts`.

Rate limiting alone is what makes a six-digit code acceptable. Without rule 4
this design would be indefensible, so the failure bookkeeping in `check` is
not optional -- it is the control.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db.entities import OtpAttempt, OtpCode

CODE_LENGTH = 6
SIGNUP = "signup"
LOGIN = "login"


@dataclass(frozen=True)
class Policy:
    """The §3.5 rules, with the §13.1 defaults."""

    signup_ttl: dt.timedelta = dt.timedelta(seconds=600)
    login_ttl: dt.timedelta = dt.timedelta(seconds=300)
    max_attempts: int = 5          # per code
    max_failed_codes: int = 5      # in a row, per address
    lockout: dt.timedelta = dt.timedelta(minutes=15)

    @classmethod
    def from_settings(cls, settings) -> "Policy":
        return cls(
            signup_ttl=dt.timedelta(seconds=settings.otp_signup_ttl_seconds),
            login_ttl=dt.timedelta(seconds=settings.otp_login_ttl_seconds),
            max_attempts=settings.otp_max_attempts,
            max_failed_codes=settings.otp_max_failed_codes,
            lockout=dt.timedelta(minutes=settings.otp_lockout_minutes),
        )

    def ttl(self, purpose: str) -> dt.timedelta:
        return self.signup_ttl if purpose == SIGNUP else self.login_ttl


class OtpError(RuntimeError):
    pass


class LockedOut(OtpError):
    def __init__(self, until: dt.datetime) -> None:
        self.until = until
        super().__init__("too many incorrect codes; try again later")


@dataclass(frozen=True)
class IssuedCode:
    code: str            # returned once, to be mailed. Never stored.
    expires_at: dt.datetime
    ttl_seconds: int


@dataclass(frozen=True)
class Checked:
    """The outcome of one attempt at a code."""

    ok: bool
    row: OtpCode | None = None       # the code that matched (already deleted)
    no_code: bool = False            # none was issued, or it expired
    remaining: int = 0               # attempts left before the code or the address dies
    locked: bool = False             # this attempt locked the address


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(moment: dt.datetime) -> dt.datetime:
    # Postgres returns timestamptz as an aware datetime; SQLite, which the API
    # tests run on, returns it naive. Comparing the two raises TypeError.
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.timezone.utc)


def _normal(email: str) -> str:
    return email.strip().lower()


def hash_code(secret_key: str, email: str, code: str) -> str:
    """Keyed hash, salted with the address.

    The address in the message means a code stolen for one account cannot be
    replayed against another, and the key means a database dump alone is not
    enough to forge one.
    """
    message = f"{_normal(email)}:{code}".encode()
    return hmac.new(secret_key.encode(), message, hashlib.sha256).hexdigest()


def issue(session: Session, secret_key: str, email: str, purpose: str,
          policy: Policy, *, invitation_id: int | None = None) -> IssuedCode:
    """A new code for this address and purpose, replacing any earlier one.

    Only the hash is written. The caller mails the code and commits.
    """
    email = _normal(email)
    code = f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"
    now = _now()
    expires = now + policy.ttl(purpose)

    # A new code cancels the old one (§3.5), and expired codes go with it.
    session.execute(delete(OtpCode).where(
        OtpCode.email == email, OtpCode.purpose == purpose))
    session.flush()
    session.add(OtpCode(
        email=email, purpose=purpose, code_hash=hash_code(secret_key, email, code),
        expires_at=expires, attempts=0, invitation_id=invitation_id,
        created_at=now,
    ))
    session.flush()
    return IssuedCode(code=code, expires_at=expires,
                      ttl_seconds=int(policy.ttl(purpose).total_seconds()))


def pending(session: Session, email: str, purpose: str) -> OtpCode | None:
    """The live code for this address and purpose, without consuming it."""
    row = session.scalar(select(OtpCode).where(
        OtpCode.email == _normal(email), OtpCode.purpose == purpose))
    if row is None or _aware(row.expires_at) <= _now():
        return None
    return row


def check(session: Session, secret_key: str, email: str, purpose: str,
          code: str, policy: Policy) -> Checked:
    """One attempt. Deletes the code on success; counts a failure otherwise.

    Expiry is checked first, and the comparison is constant-time. The caller
    commits before refusing, or the counts roll back with the refusal -- the
    first version lost them that way, so the lockout could never fire.
    """
    email = _normal(email)
    row = session.scalar(select(OtpCode).where(
        OtpCode.email == email, OtpCode.purpose == purpose))
    if row is None:
        return Checked(ok=False, no_code=True)
    if _aware(row.expires_at) <= _now():
        session.delete(row)
        session.flush()
        return Checked(ok=False, no_code=True)

    candidate = hash_code(secret_key, email, code)
    # compare_digest, not ==: an early-exit comparison leaks how many leading
    # characters were right, one request at a time.
    if hmac.compare_digest(candidate, row.code_hash):
        session.delete(row)          # single use, whatever happens next
        record_success(session, email)
        session.flush()
        return Checked(ok=True, row=row)

    row.attempts += 1
    failed, locked = record_failure(session, email, policy)
    left_on_code = policy.max_attempts - row.attempts
    if left_on_code <= 0 or locked:
        session.delete(row)          # the code dies with its fifth attempt
    session.flush()
    remaining = max(0, min(left_on_code, policy.max_failed_codes - failed))
    return Checked(ok=False, remaining=remaining, locked=locked)


# --------------------------------------------------------------- lockout ----

def check_not_locked(session: Session, email: str) -> None:
    row = _attempt_row(session, email)
    if row is None or row.locked_until is None:
        return
    until = _aware(row.locked_until)
    if until > _now():
        raise LockedOut(until)
    # window has passed; reset
    row.failed_count = 0
    row.locked_until = None
    session.flush()


def record_failure(session: Session, email: str, policy: Policy) -> tuple[int, bool]:
    """Count a wrong code, and lock the address at the threshold.

    Returns (failed codes in a row, whether this one locked the address).
    """
    row = _attempt_row(session, email)
    if row is None:
        row = OtpAttempt(email=_normal(email), failed_count=0)
        session.add(row)
        session.flush()

    row.failed_count += 1
    row.updated_at = _now()
    locked = False
    if row.failed_count >= policy.max_failed_codes:
        row.locked_until = _now() + policy.lockout
        locked = True
    session.flush()
    return row.failed_count, locked


def record_success(session: Session, email: str) -> None:
    row = _attempt_row(session, email)
    if row is not None:
        row.failed_count = 0
        row.locked_until = None
        row.updated_at = _now()
        session.flush()


def _attempt_row(session: Session, email: str) -> OtpAttempt | None:
    return session.scalar(
        select(OtpAttempt).where(OtpAttempt.email == _normal(email))
    )
