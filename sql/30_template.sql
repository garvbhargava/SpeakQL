-- SpeakQL · speakql_template, the empty hosted database (§9.1)
--
-- Run by scripts/bootstrap.sh as speakql_owner, connected to speakql_template,
-- after the roles exist and before the template is marked as one. Every hosted
-- database is created as a copy of it: the seeded warehouses on a fresh volume,
-- and each "new database" an owner uploads into (§8.2). A copy starts with the
-- member_edits schema, the schema grants and the default privileges below.
--
-- Database-level grants are not copied with a template, so whoever creates a
-- hosted database also grants CONNECT on it to speakql_ro, speakql_write and
-- speakql_edits_rw and revokes it from PUBLIC, as sql/20_warehouse.sql does.
--
-- Every statement is safe to repeat. PostgreSQL refuses to copy a database
-- while any session is connected to it, so nothing connects to the template
-- after bootstrap.

\set ON_ERROR_STOP on

BEGIN;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO speakql_ro, speakql_write;
GRANT USAGE, CREATE ON SCHEMA public TO speakql_upload_ddl;

CREATE SCHEMA IF NOT EXISTS member_edits;
GRANT USAGE, CREATE ON SCHEMA member_edits TO speakql_edits_rw;
GRANT USAGE ON SCHEMA member_edits TO speakql_ro;

-- tables an upload creates: readable by the read path
ALTER DEFAULT PRIVILEGES FOR ROLE speakql_upload_ddl IN SCHEMA public
    GRANT SELECT ON TABLES TO speakql_ro;
-- overlay tables: readable by the read path, which applies only the caller's own
ALTER DEFAULT PRIVILEGES FOR ROLE speakql_edits_rw IN SCHEMA member_edits
    GRANT SELECT ON TABLES TO speakql_ro;

COMMIT;
