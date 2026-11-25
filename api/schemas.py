"""The API contract (§10).

**This file is the single definition of every request and response shape,
and of every event in the answer stream** (§2.3). If §10 and this file
disagree, this file is wrong.

One rule shows up throughout and is worth stating once: **no shape here has a
field the generated SQL could occupy** (§10.6, v6.1). Not for an analyst, not
in Workbench, not in an error. The SQL is kept in query_log.generated_sql for
measurement and nowhere a client can reach. tests/test_no_sql.py proves it.

Additions to §10 that were agreed for step 3 and are recorded for the spec
update at step 9: `thread_id` in the `done` event, and `layer` and
`live_value` in the error envelope (app/errors.py).
"""

from __future__ import annotations

import datetime as dt
import decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

DbRole = Literal["analyst", "viewer"]
Persona = Literal["workbench", "readout"]


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


def plain(value: Any) -> Any:
    """A database value as JSON carries it: numbers as numbers (a Decimal
    becomes an int when it is whole, a float otherwise), dates and times as
    ISO 8601 text, anything else as text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


# ================================================================ errors ====

class ErrorBody(Model):
    code: str
    message: str
    rule: str | None = None
    layer: int | None = None
    retry_after: int | None = None
    live_value: Any = None


class ErrorOut(Model):
    """Every 4xx and 5xx (§10.7). Built in app/errors.py."""

    error: ErrorBody


# ======================================================= shared objects ====

class PersonOut(Model):
    id: int
    email: str
    product_role: Literal["owner", "member"]
    state: str


class OrganisationOut(Model):
    id: int
    name: str
    kind: Literal["company", "personal"]
    domain: str | None


class GrantOut(Model):
    """A grant. `id` is None for an owner's implicit analyst access to every
    database of their organisation, which is not a stored grant."""

    id: int | None
    person_id: int
    connection_id: int
    connection_name: str
    db_role: DbRole


class GrantIn(Model):
    connection_id: int
    db_role: DbRole


# ========================================================= 10.1 auth ====

class SignupIn(Model):
    email: EmailStr
    # From the invitation link. Checked FIRST, before any domain lookup, so it
    # works for any address -- including free-mail under invite_only (§3.4).
    invite_token: str | None = Field(default=None, min_length=16, max_length=128)


class SignupOut(Model):
    """What happens next, stated before the person commits to it (§3.4).

    first_user: a company domain nobody has registered -- the interface asks
    "setting up or joining?" once. personal: a free-mail address, which gets
    a workspace of its own. organisation: the name of the one being joined,
    by domain or by invitation. grants: what an invitation gives.
    """

    first_user: bool
    personal: bool | None = None
    domain: str | None = None
    organisation: str | None = None
    grants: list[GrantIn] | None = None


class VerifyIn(Model):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    # Only consulted when signup said first_user; required then.
    role_choice: Literal["setting_up", "joining"] | None = None


class SessionOut(Model):
    access_token: str
    refresh_token: str
    person: PersonOut
    organisation: OrganisationOut


class LoginIn(Model):
    email: EmailStr


class LoginStarted(Model):
    """`sent` is true for any well-formed address: whether an account exists
    is not something this route will tell a stranger (§3.5)."""

    sent: bool
    ttl_seconds: int
    resend_after: int


class LoginVerifyIn(Model):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class RefreshIn(Model):
    refresh_token: str


class RefreshOut(Model):
    access_token: str


class MeOut(Model):
    person: PersonOut
    organisation: OrganisationOut
    grants: list[GrantOut]
    persona: Persona


# ================================================= 10.2 organisation ====

class OrgSummary(Model):
    organisation: OrganisationOut
    database_count: int
    people_count: int
    open_merges: int


class PersonRow(Model):
    person: PersonOut
    product_role: Literal["owner", "member"]
    state: str
    grants: list[GrantOut]


class InvitationIn(Model):
    email: EmailStr
    grants: list[GrantIn] = Field(default_factory=list)


class InvitationRef(Model):
    """Never the token: that goes to the invitee's inbox and nowhere else."""

    id: int
    email: str
    grants: list[GrantIn]


class InvitationOut(Model):
    invitation: InvitationRef
    expires_at: dt.datetime


class ApproveOut(Model):
    person: PersonOut


class GrantCreate(Model):
    person_id: int
    connection_id: int
    db_role: DbRole


class GrantWrapped(Model):
    grant: GrantOut


class ConnectionRef(Model):
    id: int
    name: str


class AccessOut(Model):
    """people x connections. grid[i][j] is the db_role person i holds on
    connection j, or null. An owner is analyst on everything."""

    people: list[PersonOut]
    connections: list[ConnectionRef]
    grid: list[list[DbRole | None]]


class ReadOnlyIn(Model):
    connection_id: int
    table: str = Field(min_length=1, max_length=200)
    read_only: bool


class ReadOnlyOut(Model):
    table: str
    editable: bool


# ===================================== 10.3 databases, uploads, schema ====

class ConnectionItem(Model):
    """Note what is absent: credentials.

    Not masked, not partially shown -- absent. This response model has no
    field they could occupy, so an accidental `.model_dump()` of a row cannot
    leak one (§10.3).
    """

    id: int
    name: str
    origin: Literal["hosted", "external", "upload"]
    table_count: int
    row_count: int | None
    db_role: DbRole
    editable: bool


class RegisterConnection(Model):
    """Every part is bounded. The URL is built with URL.create, which escapes
    each part -- these patterns are the second line, so a part that is not a
    hostname, a database name or a role name never reaches it at all."""

    name: str = Field(min_length=1, max_length=120)
    host: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9.:\-]+$")
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63, pattern=r"^[A-Za-z0-9_$\-]+$")
    user: str = Field(min_length=1, max_length=63, pattern=r"^[A-Za-z0-9_.@$\-]+$")
    password: str = Field(min_length=1, max_length=256)


class ConnectionCheck(Model):
    """The four checks of §8.3, reported one at a time rather than as one
    boolean. "Connection failed" is the least useful message a form can give."""

    check: Literal["host", "tls", "query", "privileges"]
    passed: bool
    detail: str


class RegisterResult(Model):
    """`connection` is null when a check failed; `checks` says which."""

    connection: ConnectionItem | None
    checks: list[ConnectionCheck]


class PreviewOut(Model):
    columns: list[str]
    inferred_types: list[str]
    suggested_name: str
    warnings: list[str]
    # D10, gaps 13 and 14: the row count before loading; with a destination,
    # the final "<database>.<table>" and why it would be refused, or null.
    row_count: int
    created_object: str | None = None
    refused: str | None = None


class Destination(Model):
    """Where an upload lands (§8.2). Sent as a JSON string in the multipart
    form field `destination`."""

    mode: Literal["new", "existing"]
    connection_id: int | None = None
    database_name: str | None = Field(default=None, max_length=63)
    table_name: str = Field(min_length=1, max_length=63)


class TypeReportItem(Model):
    column: str
    original: str
    data_type: str
    renamed: bool
    fell_back_to_text: bool


class DatasetRef(Model):
    id: int
    file_name: str
    connection_id: int
    table: str


class DatasetOut(Model):
    dataset: DatasetRef
    created_object: str
    rows_loaded: int
    type_report: list[TypeReportItem]
    reindexed: bool


class SchemaColumnOut(Model):
    name: str
    data_type: str
    description: str | None
    is_public: bool


class SchemaTable(Model):
    """`primary_key` is the column every correction names (null when the
    table has none, or when a viewer cannot see it). `not_editable_because`
    says why `editable` is false, and is null exactly when it is true (D10,
    gaps 4 and 5)."""

    name: str
    columns: list[SchemaColumnOut]
    is_public: bool
    editable: bool
    primary_key: str | None = None
    read_only: bool = False
    not_editable_because: Literal["external", "read_only", "no_primary_key",
                                  "viewer"] | None = None


class SchemaOut(Model):
    tables: list[SchemaTable]


# ============================================================ 10.4 ask ====

class AskIn(Model):
    question: str = Field(min_length=1, max_length=2000)
    connection_id: int
    thread_id: int | None = None
    # A display choice (§3.6). A viewer grant is always answered in Readout.
    persona: Persona


class ClarifyIn(Model):
    clarification_id: int
    option_id: str = Field(min_length=1, max_length=40)


class FeedbackIn(Model):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)


class ThreadOut(Model):
    id: int
    title: str
    updated_at: dt.datetime
    connection_id: int | None = None   # the database it asks (D10, gap 9)


class StoredOutcome(Model):
    """The terminal event a turn ended with, as it was sent."""

    event: str
    data: dict[str, Any]


class MessageOut(Model):
    """One turn as typed, as understood, and the terminal event that was
    shown -- never the SQL, which is not stored with a message at all."""

    id: int
    question: str
    resolved_question: str | None
    answer: StoredOutcome | None
    created_at: dt.datetime
    latency_ms: int | None = None      # what `done` said (D10, gap 10)


class ThreadDetail(Model):
    thread: ThreadOut
    messages: list[MessageOut]


# -------------------------------------------------- the stream (§10.6) ----
# One `stage` per pipeline step reached, then exactly one terminal event
# (answer, clarification, blocked, refusal or error), then `done`.

class StageEvent(Model):
    step: int
    name: str


class ClarifyOption(Model):
    id: str
    label: str
    definition: str


class ClarificationEvent(Model):
    clarification_id: int
    options: list[ClarifyOption]


class BlockedEvent(Model):
    """The rule that fired and its layer. statement_kind names what was
    refused (DELETE, say), never the statement itself, and is absent when
    layer 1 fired: nothing was generated."""

    rule: str
    layer: int
    statement_kind: str | None = None


class RefusalEvent(Model):
    reason: str
    would_need: str


class Seal(Model):
    """route: local when CodeT5's SQL ran, fallback when Gemma's did.
    confidence: CodeT5's, and null on a fallback answer (§5.3). escalated:
    CodeT5 ran and the question went to Gemma (§5.2)."""

    route: Literal["local", "fallback"]
    confidence: float | None
    escalated: bool
    latency_ms: int
    row_count: int
    used_pending: bool
    truncated: bool


class PendingCell(Model):
    """A cell showing the caller's own pending correction: `row` indexes the
    rows it sits in (D10, gap 2)."""

    row: int
    column: str


class Incomplete(Model):
    """Rows left out of an aggregate because the value it needed was
    missing: how many, and which column (`table.column`). `rows` are those
    rows themselves, key included, so each missing cell can take a value;
    at most 100 of them, while `excluded_rows` stays the full count (D10,
    gap 1)."""

    excluded_rows: int
    column: str
    table: str | None = None
    pk_column: str | None = None
    rows: list[dict[str, Any]] = Field(default_factory=list)
    pending_cells: list[PendingCell] = Field(default_factory=list)


class ChartOut(Model):
    chart: Literal["number", "bar", "line", "table"]
    label_column: str | None = None
    value_column: str | None = None
    reason: str = ""


class AnswerEvent(Model):
    """`rows` are objects keyed by column name. `headline` is the single
    value when the result is one, otherwise the number of rows."""

    headline: str
    rows: list[dict[str, Any]]
    truncated: bool
    incomplete: Incomplete | None = None
    chart: ChartOut | None = None
    explanation: str
    seal: Seal
    pending_cells: list[PendingCell] = Field(default_factory=list)   # D10, gap 2


class ErrorEvent(Model):
    code: str
    message: str
    retryable: bool


class DoneEvent(Model):
    message_id: int
    latency_ms: int
    # The thread this turn landed in, so a follow-up can name it (§14.2
    # step 12). An addition to §10.6, recorded for step 9.
    thread_id: int


# ========================================== 10.5 corrections, merges ====

class CorrectIn(Model):
    connection_id: int
    table: str = Field(min_length=1, max_length=200)
    pk_column: str = Field(min_length=1, max_length=63)
    pk_value: str | int
    column: str = Field(min_length=1, max_length=63)
    value: str | int | float | None
    # EDIT_REQUIRE_NOTE=true (§13.1): every correction says why.
    note: str = Field(min_length=1, max_length=500)


class CorrectOut(Model):
    """mode: applied when an owner's write landed in the real table; pending
    when a member's waits in their overlay. recalculated: the open answer
    should be asked again, because the data under it changed for this
    person."""

    row: dict[str, Any]
    mode: Literal["applied", "pending"]
    edit_id: int | None = None
    merge_id: int | None = None
    recalculated: bool


class UndoIn(Model):
    edit_id: int
    note: str | None = Field(default=None, max_length=500)


class UndoOut(Model):
    row: dict[str, Any]
    edit_id: int
    recalculated: bool


class MemberRef(Model):
    id: int
    email: str


class MergeItem(Model):
    id: int
    table: str
    row_key: str
    before: str | None
    proposed: str | None
    live: str | None
    note: str | None
    member: MemberRef
    state: Literal["open", "merged", "rejected", "stale"]
    raised_at: dt.datetime
    # D10, gaps 7 and 8: the corrected cell and its database, and the decision.
    column: str
    pk_column: str
    pk_value: str
    connection_id: int
    connection_name: str
    reason: str | None = None
    decided_at: dt.datetime | None = None


class ResolveIn(Model):
    decision: Literal["approve", "reject", "apply_anyway"]
    reason: str | None = Field(default=None, max_length=500)
    # Decision D16: required with apply_anyway -- the live value the owner was
    # shown. The fresh request is raised against it (§7.4 step 4).
    live_value: str | None = Field(default=None, max_length=10_000)


class ResolveOut(Model):
    state: Literal["merged", "rejected", "stale"]
    live_value: str | None = None


class ModelsReady(Model):
    generator: bool
    retriever: bool


class HealthOut(Model):
    status: Literal["ok", "degraded"]
    models_ready: ModelsReady
    fallback_reachable: bool
    version: str
