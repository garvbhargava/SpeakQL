-- SpeakQL · metadata schema, database speakql_meta (Backend Plan §5.2)
--
-- Owned by the API. This is the application's own data -- never a customer's
-- warehouse. Run by scripts/bootstrap.sh after 00_roles.sql.

\set ON_ERROR_STOP on

-- ------------------------------------------------------- organisations ----
-- kind is 'company' or 'personal'. domain is NULL for personal, and that null
-- is the whole tenant-isolation guarantee: domain_resolver asks
--   WHERE domain = ? AND kind = 'company'
-- and a NULL never equals anything, so a personal workspace can never be
-- reached by domain. Two people signing up with gmail.com get two rows here,
-- not one shared row. (§7.2)

CREATE TABLE IF NOT EXISTS organisations (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT        NOT NULL,
    kind         TEXT        NOT NULL CHECK (kind IN ('company', 'personal')),
    domain       TEXT        NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- a company must have a domain; a personal workspace must not have one
    CONSTRAINT org_domain_matches_kind CHECK (
        (kind = 'company'  AND domain IS NOT NULL) OR
        (kind = 'personal' AND domain IS NULL)
    )
);

-- Only one company may claim a domain. Personal rows are excluded because
-- their domain is NULL, and a partial index keeps them out entirely.
CREATE UNIQUE INDEX IF NOT EXISTS organisations_company_domain_key
    ON organisations (lower(domain)) WHERE kind = 'company';

-- --------------------------------------------------------------- people ----
CREATE TABLE IF NOT EXISTS people (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT        NOT NULL,
    org_id        BIGINT      NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
    product_role  TEXT        NOT NULL CHECK (product_role IN ('owner', 'member')),
    state         TEXT        NOT NULL DEFAULT 'pending'
                              CHECK (state IN ('pending', 'active', 'suspended')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS people_email_key ON people (lower(email));
CREATE INDEX IF NOT EXISTS people_org_idx ON people (org_id);

-- ---------------------------------------------------------- connections ----
-- A warehouse the organisation can ask about. Every engine that reaches it is
-- built from this row (db/tenant_engine.py), which is what guarantees a
-- question runs on the database it was about. Three kinds:
--   internal   a warehouse on this server (the seeded demo warehouses)
--   uploaded   a hosted database an upload created (§8.2); before v6.1,
--              the organisation's own schema inside speakql_uploads
--   external   an owner-registered database; credentials encrypted at rest,
--              never returned by any endpoint (§9.3)
CREATE TABLE IF NOT EXISTS connections (
    id             BIGSERIAL PRIMARY KEY,
    org_id         BIGINT      NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
    name           TEXT        NOT NULL,
    kind           TEXT        NOT NULL CHECK (kind IN ('internal', 'external', 'uploaded')),
    host           TEXT        NULL,
    port           INTEGER     NULL,
    database_name  TEXT        NOT NULL,
    secret_cipher  BYTEA       NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (org_id, name)
);

-- --------------------------------------------------------- access_grants ----
-- person x connection, carrying the DATABASE role. This is the second axis of
-- permission and it lives on the grant, never on the person -- which is what
-- lets one person be an analyst on Sales and a viewer on Support. (§6.4)
CREATE TABLE IF NOT EXISTS access_grants (
    id             BIGSERIAL PRIMARY KEY,
    person_id      BIGINT      NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    connection_id  BIGINT      NOT NULL REFERENCES connections (id) ON DELETE CASCADE,
    db_role        TEXT        NOT NULL CHECK (db_role IN ('analyst', 'viewer')),
    granted_by     BIGINT      NULL REFERENCES people (id),
    granted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at     TIMESTAMPTZ NULL,
    UNIQUE (person_id, connection_id)
);

CREATE INDEX IF NOT EXISTS access_grants_person_idx ON access_grants (person_id)
    WHERE revoked_at IS NULL;

-- ---------------------------------------------------------- invitations ----
CREATE TABLE IF NOT EXISTS invitations (
    id           BIGSERIAL PRIMARY KEY,
    org_id       BIGINT      NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
    email        TEXT        NOT NULL,
    token_hash   TEXT        NOT NULL UNIQUE,
    product_role TEXT        NOT NULL CHECK (product_role IN ('owner', 'member')),
    grants_json  JSONB       NOT NULL DEFAULT '[]'::jsonb,
    expires_at   TIMESTAMPTZ NOT NULL,
    redeemed_at  TIMESTAMPTZ NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ------------------------------------------------------- schema_registry ----
-- One row per column. is_public decides what a viewer may read.
CREATE TABLE IF NOT EXISTS schema_registry (
    id             BIGSERIAL PRIMARY KEY,
    connection_id  BIGINT  NOT NULL REFERENCES connections (id) ON DELETE CASCADE,
    schema_name    TEXT    NOT NULL,
    table_name     TEXT    NOT NULL,
    column_name    TEXT    NOT NULL,
    data_type      TEXT    NOT NULL,
    description    TEXT    NULL,
    is_public      BOOLEAN NOT NULL DEFAULT FALSE,
    -- "schema.table.column" this column points at, for a single-column foreign
    -- key. It is how the generator learns the join path: without it, a model
    -- asked for sales by region joins orders straight to regions on a
    -- region_id that orders does not have.
    references_to  TEXT    NULL,
    -- Whether the column accepts NULL. "How many shipments have no units
    -- recorded" is IS NULL, and a generator that cannot see this writes
    -- units = 0.
    is_nullable    BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (connection_id, schema_name, table_name, column_name)
);

-- Added after the first version of this file. Idempotent, so bootstrap can be
-- run again over a database created before they existed.
ALTER TABLE schema_registry ADD COLUMN IF NOT EXISTS references_to TEXT NULL;
ALTER TABLE schema_registry ADD COLUMN IF NOT EXISTS is_nullable BOOLEAN NOT NULL DEFAULT TRUE;

-- -------------------------------------------------------- editable_tables ----
-- Default: every table with a primary key. A change that cannot be pinned to
-- one row cannot be checked, so a table without one is never editable.
CREATE TABLE IF NOT EXISTS editable_tables (
    id             BIGSERIAL PRIMARY KEY,
    connection_id  BIGINT NOT NULL REFERENCES connections (id) ON DELETE CASCADE,
    schema_name    TEXT   NOT NULL,
    table_name     TEXT   NOT NULL,
    pk_column      TEXT   NOT NULL,
    UNIQUE (connection_id, schema_name, table_name)
);

-- An owner can mark a table read-only (POST /api/org/tables/readonly, §10.2).
-- The row stays -- it still records the key -- and core/edit_validator.py
-- refuses corrections while editable is false. marked_by is who said so.
ALTER TABLE editable_tables ADD COLUMN IF NOT EXISTS editable BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE editable_tables ADD COLUMN IF NOT EXISTS marked_by BIGINT NULL REFERENCES people (id);

-- --------------------------------------------------------- member_edits ----
CREATE TABLE IF NOT EXISTS member_edits (
    id             BIGSERIAL PRIMARY KEY,
    person_id      BIGINT      NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    connection_id  BIGINT      NOT NULL REFERENCES connections (id) ON DELETE CASCADE,
    schema_name    TEXT        NOT NULL,
    table_name     TEXT        NOT NULL,
    pk_column      TEXT        NOT NULL,
    pk_value       TEXT        NOT NULL,
    column_name    TEXT        NOT NULL,
    before_value   TEXT        NULL,
    after_value    TEXT        NOT NULL,
    note           TEXT        NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- -------------------------------------------------------- merge_requests ----
-- stale is a state, not an error: the row moved after the request was raised,
-- so applying it would destroy a newer verified value. (§10.5)
CREATE TABLE IF NOT EXISTS merge_requests (
    id             BIGSERIAL PRIMARY KEY,
    member_edit_id BIGINT      NOT NULL REFERENCES member_edits (id) ON DELETE CASCADE,
    decided_by     BIGINT      NULL REFERENCES people (id),
    state          TEXT        NOT NULL DEFAULT 'open'
                               CHECK (state IN ('open', 'merged', 'rejected', 'stale')),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at     TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS merge_requests_open_idx ON merge_requests (state)
    WHERE state = 'open';
-- Why a request was rejected, shown to the member (D10, gap 8; §7.4 step 5).
ALTER TABLE merge_requests ADD COLUMN IF NOT EXISTS reason TEXT NULL;

-- ------------------------------------------------------ uploaded_datasets ----
CREATE TABLE IF NOT EXISTS uploaded_datasets (
    id             BIGSERIAL PRIMARY KEY,
    connection_id  BIGINT      NOT NULL REFERENCES connections (id) ON DELETE CASCADE,
    original_name  TEXT        NOT NULL,
    schema_name    TEXT        NOT NULL,
    table_name     TEXT        NOT NULL,
    row_count      BIGINT      NOT NULL,
    uploaded_by    BIGINT      NOT NULL REFERENCES people (id),
    uploaded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- --------------------------------------------- threads, messages, asking ----
CREATE TABLE IF NOT EXISTS threads (
    id          BIGSERIAL PRIMARY KEY,
    person_id   BIGINT      NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    title       TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- §11.1: a thread list is ordered by its last turn, not its first.
ALTER TABLE threads ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
-- The database the thread asks, so a past thread can continue (D10, gap 9).
-- NULL for threads started before it was recorded.
ALTER TABLE threads ADD COLUMN IF NOT EXISTS connection_id BIGINT NULL
    REFERENCES connections (id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS messages (
    id          BIGSERIAL PRIMARY KEY,
    thread_id   BIGINT      NOT NULL REFERENCES threads (id) ON DELETE CASCADE,
    person_id   BIGINT      NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    question    TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- §11.1: each turn as typed (question) and as understood (resolved_question),
-- and the terminal event the person was shown (answer), so a thread can be
-- reopened. There is deliberately no sql column here: the generated SQL is
-- kept in query_log.generated_sql only, and nothing that serves a thread can
-- reach it.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS resolved_question TEXT NULL;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS answer JSONB NULL;
-- The turn's end-to-end time, as `done.latency_ms` said (D10, gap 10).
ALTER TABLE messages ADD COLUMN IF NOT EXISTS latency_ms INTEGER NULL;

CREATE TABLE IF NOT EXISTS clarifications (
    id          BIGSERIAL PRIMARY KEY,
    message_id  BIGINT      NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    options     JSONB       NOT NULL,
    chosen      TEXT        NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- What POST /api/ask/{id}/clarify resumes from (§10.4): which round this is
-- (CLARIFY_MAX_ROUNDS=1), the question as resolved at step 3, and the
-- database and persona it was asked on.
ALTER TABLE clarifications ADD COLUMN IF NOT EXISTS round INTEGER NOT NULL DEFAULT 1;
ALTER TABLE clarifications ADD COLUMN IF NOT EXISTS question TEXT NULL;
ALTER TABLE clarifications ADD COLUMN IF NOT EXISTS connection_id BIGINT NULL
    REFERENCES connections (id) ON DELETE CASCADE;
ALTER TABLE clarifications ADD COLUMN IF NOT EXISTS persona TEXT NULL;

CREATE TABLE IF NOT EXISTS feedback (
    id          BIGSERIAL PRIMARY KEY,
    message_id  BIGINT      NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    person_id   BIGINT      NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    rating      SMALLINT    NOT NULL CHECK (rating IN (-1, 1)),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (message_id, person_id)
);

ALTER TABLE feedback ADD COLUMN IF NOT EXISTS comment TEXT NULL;

-- ------------------------------------------------------- one-time codes ----
-- §3.5 and §11.1. A code is stored only as its hash, compared in constant
-- time, deleted on use, and lives here rather than in the API's memory, so a
-- restart does not invalidate a code somebody is about to type. A new code
-- for the same address and purpose replaces the old one. invitation_id
-- carries an invitation from signup to verify.
CREATE TABLE IF NOT EXISTS otp_codes (
    id             BIGSERIAL PRIMARY KEY,
    email          TEXT        NOT NULL,
    purpose        TEXT        NOT NULL CHECK (purpose IN ('signup', 'login')),
    code_hash      TEXT        NOT NULL,
    expires_at     TIMESTAMPTZ NOT NULL,
    attempts       INTEGER     NOT NULL DEFAULT 0,
    invitation_id  BIGINT      NULL REFERENCES invitations (id) ON DELETE CASCADE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (email, purpose)
);

-- The lockout counter (§3.5: five failed codes in a row, fifteen minutes).
CREATE TABLE IF NOT EXISTS otp_attempts (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT        NOT NULL,
    failed_count  INTEGER     NOT NULL DEFAULT 0,
    locked_until  TIMESTAMPTZ NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (email)
);

-- A database created before v6.1 named the counter `failures`. Renamed in
-- place, so the counts it holds are kept.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'otp_attempts' AND column_name = 'failures') THEN
        ALTER TABLE otp_attempts RENAME COLUMN failures TO failed_count;
    END IF;
END
$$;

-- ----------------------------------------------------------- the 3 logs ----
-- Each has exactly one writer. query_log gets a row on EVERY path -- answered,
-- refused, blocked and failed alike -- which is what makes the measurement
-- honest. (§20)

CREATE TABLE IF NOT EXISTS query_log (
    id              BIGSERIAL PRIMARY KEY,
    person_id       BIGINT      NOT NULL REFERENCES people (id),
    org_id          BIGINT      NOT NULL REFERENCES organisations (id),
    connection_id   BIGINT      NULL REFERENCES connections (id),
    question        TEXT        NOT NULL,
    outcome         TEXT        NOT NULL CHECK (outcome IN
                        ('answered', 'clarified', 'blocked', 'refused', 'failed', 'rate_limited')),
    route           TEXT        NULL,
    -- Which model wrote the statement. With two generators, "confidence 0.61"
    -- means different things depending on which produced it, and the week-9
    -- threshold sweep has to tell them apart.
    generator       TEXT        NULL,
    generated_sql   TEXT        NULL,
    confidence      NUMERIC(4, 3) NULL,
    latency_ms      INTEGER     NULL,
    row_count       INTEGER     NULL,
    refused_by      TEXT        NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Added after the first version of this file. It has to come AFTER the CREATE
-- above: ADD COLUMN IF NOT EXISTS tolerates a column that is already there,
-- not a table that is not, so placing it earlier in the file made a fresh
-- bootstrap fail on the line.
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS generator TEXT NULL;

-- §12.1, v6.1. route is now local, fallback or none (none: nothing was
-- generated, including a rate-limited request, §10.8). mode is read or
-- correct; every accuracy figure is computed over mode = 'read' AND
-- used_pending = false. reject_layer is the safety layer that fired.
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS resolved_question TEXT NULL;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'read';
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS persona TEXT NULL;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS clarified BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS used_pending BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS valid BOOLEAN NULL;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS reject_layer SMALLINT NULL;

CREATE INDEX IF NOT EXISTS query_log_org_idx ON query_log (org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS edit_log (
    id             BIGSERIAL PRIMARY KEY,
    person_id      BIGINT      NOT NULL REFERENCES people (id),
    connection_id  BIGINT      NOT NULL REFERENCES connections (id),
    schema_name    TEXT        NOT NULL,
    table_name     TEXT        NOT NULL,
    pk_column      TEXT        NOT NULL,
    pk_value       TEXT        NOT NULL,
    column_name    TEXT        NOT NULL,
    before_value   TEXT        NULL,
    after_value    TEXT        NULL,
    note           TEXT        NULL,
    via_merge_id   BIGINT      NULL REFERENCES merge_requests (id),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- An undo is a second row pointing at the change it reverses (§12.4):
-- append-only, nothing is ever deleted.
ALTER TABLE edit_log ADD COLUMN IF NOT EXISTS undo_of BIGINT NULL REFERENCES edit_log (id);

CREATE TABLE IF NOT EXISTS audit_log (
    id          BIGSERIAL PRIMARY KEY,
    person_id   BIGINT      NULL REFERENCES people (id),
    org_id      BIGINT      NULL REFERENCES organisations (id),
    action      TEXT        NOT NULL,
    target      TEXT        NULL,
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_log_org_idx ON audit_log (org_id, created_at DESC);
