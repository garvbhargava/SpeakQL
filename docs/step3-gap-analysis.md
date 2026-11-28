# Step 3 (the API to v6.1): read-only analysis, handed over

Produced on 18 November 2026 by the conversation that started step 3 and was then switched to step 2.
Everything below was read from the worktree `C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3`
(branch `v61/3-api`, created from `Backend` at `a2e6cc4`) and from `docs/backend-spec-v6.1.md`.
Nothing was implemented. Where the two verification sections disagree with the gap analysis, the
verification sections were written later and check it: read them as corrections.

## Setup already done for step 3

- Worktree created with `git -C Backend worktree add ../Backend-step3 -b v61/3-api Backend`.
- `Backend-step3/ml/checkpoints/generator` (8 files) and `.../retriever` (11 files) are real copies of
  `Backend/ml/checkpoints` as of 26 September 2026 (the six-table models), checksums verified; git ignores them.
  The three experiment folders (generator-stage1, -random-cut, -unbalanced) were not copied.
- Not yet done: the worktree's `.env` does not exist; no step-3 containers have been started.

## Isolation facts checked (no containers were started)

- `docker-compose.yml` sets `name: speakql-backend`, so any `docker compose` command run from the worktree
  without an override targets step 2's running stack. Tested on a throwaway file: `COMPOSE_PROJECT_NAME`
  in a `.env` beside the compose file, or `-p`, moves the project (and its named volumes) to
  `speakql-step3_*`; `DB_PORT` in `.env` moves the published port.
- Planned `.env` for the worktree (untracked): `COMPOSE_PROJECT_NAME=speakql-step3`, `DB_PORT=5433`,
  `API_PORT=8001`, `COMPOSE_LLM_ENDPOINT=http://host.docker.internal:11434`, plus fresh dev secrets.
  Use `-p speakql-step3` on every command as well. Never start the `llm` or `trainer` services from it.
- Step 2's Ollama on 11434 is up with `gemma3:4b` (3.3 GB) loaded; the Docker VM has about 7.6 GB.
- `scripts/demo.py` defaults to http://localhost:8000, which is step 2's API: point it at 8001.
- Owner's rule: if memory or CPU runs short, stop step 3's containers, never step 2's.


---

# Gap analysis (synthesis of the five reports)

# Step 3 gap analysis: the API to v6.1

Sources: worktree `C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3` (code paths below are relative to it), `docs\backend-spec-v6.1.md` (cited as §), and `docs\coding-steps.md` Step 3 (coding-steps.md:91-119). Nothing was written. No docker, no git writes and no programs that connect to a database were run. The `Backend` folder was not read.

## 0. Baseline facts, scope and corrections to the reports

**Repository state**
- Branch `v61/3-api` is at a2e6cc4, the same commit as the `Backend` branch (`git rev-parse`). Its working tree is clean.
- `git worktree list` shows the `Backend` folder checked out on branch **`Backend`** at a2e6cc4.
- `git branch -a` shows **no `v61/2-training` branch**.
- `Backend-step3/.env` does not exist.

**Correction to reports 4 and 5: the checkpoints are there**
- `Backend-step3/ml/checkpoints/generator` and `/retriever` exist now. They are real folders, not links (PowerShell `LinkType` is empty).
- Every file is stamped 2026-11-18 02:40:49, about 11 minutes after the worktree's own files (02:29). The generator's `model.safetensors` is 241,984,552 bytes. There is no `generator-stage1` folder.
- Git ignores them (.gitignore:44) and the image excludes them (.dockerignore:12).
- Which training run they came from is UNVERIFIED.

**Counts**
- The code serves 26 routes: 24 under /api, plus `GET /health` (app/main.py:181) and `GET /` (app/main.py:218).
- §10 lists 32 routes.
- There are 157 test functions. HTTP calls happen only in test_api (25), test_corrections (6), test_ingestion (5) and test_permissions (9).

**Coupling with training code**
- `ml/` imports core modules: `core.validator` (ml/generator_eval.py:41), `core.sql_generator` (:171), `core.llm_client` (:198) and `core.schema_retriever` (ml/retriever_eval.py:31; ml/retriever_train.py:34; ml/serialize.py:15-16).
- Nothing in `ml/` calls the API.

**Not step 3 (stated by coding-steps), so leave alone**

| What | Owner | Where stated |
|---|---|---|
| Role grants | step 5 item 1 | coding-steps.md:188 |
| Conditional-UPDATE merge check | step 5 item 2 | coding-steps.md:190 |
| Write order and repair | step 5 item 3 | coding-steps.md:192 |
| Upload destinations and the 25 MB cap | step 5 item 4 | coding-steps.md:194 |
| Confidence bands and `core/clarifier.py` | step 5 item 5 | coding-steps.md:196 |
| Voice and export | step 6 | coding-steps.md:108, :206 |
| README rewrite | step 7 | coding-steps.md:221 |

## 1. Route gap table: all 32 §10 routes

In this table, "path change" means the route is renamed or moved, and "missing" means it must be built.

Every route needs a session except the exempt ones (Q1). Quoting §10: "Every route needs a valid session except signup, the login code request and health. Every route that takes an identifier checks it belongs to the caller first."

| # | Method and path (§) | Request → response (verbatim from §10) | Status | Code today | Change needed |
|---|---|---|---|---|---|
| 1 | POST /api/auth/signup (10.1) | `{email, invite_token?}` → `{first_user, personal?, domain?, organisation?, grants?}` | path + shape | Part of `POST /api/auth/start`, auth/routes.py:70-144 (schemas SignupStart/SignupStarted, schemas.py:27-48) | Keep the invitation check (:83-97) and domain resolution (:113-132). Send a signup code with a 600 s lifetime. Replace `path/reason/organisation_name/resend_after_seconds` with the §10.1 fields (Q11). No session |
| 2 | POST /api/auth/verify | `{email, code, role_choice?}` → `{access_token, refresh_token, person, organisation}` | shape | auth/routes.py:147-194. VerifyCode has `as_owner` (schemas.py:51-55). Session is `{access_token, refresh_token, token_type, expires_in}` (schemas.py:58-62) | Replace `as_owner` with `role_choice`. Handle signup codes only. Add `person` and `organisation` to the response |
| 3 | POST /api/auth/login/request-otp | `{email}` → `{sent, ttl_seconds, resend_after}` | missing | Today this is the sign-in branch of /start (auth/routes.py:98-112) plus `_throttle` (:241-268) | New route. Login code lifetime 300 s. Keep today's cooldown, caps and lockout. No session |
| 4 | POST /api/auth/login/verify | `{email, code}` → `{access_token, refresh_token, person, organisation}` | missing | Today /verify's sign_in path (auth/routes.py:155-194; existing person at :273-275) | New route. Lockout through otp.py:103-142. No session (Q1) |
| 5 | POST /api/auth/refresh | `{refresh_token}` → `{access_token}` | shape | auth/routes.py:197-210 returns the full Session | Return only `access_token` (15 minutes) |
| 6 | POST /api/auth/logout | — → 204 | auth | auth/routes.py:227-236 has no dependency | Needs a session (§10 intro; Q1). Stays stateless |
| 7 | GET /api/auth/me | — → `{person, organisation, grants[], persona}` | shape | auth/routes.py:213-224. Me = `{person_id, email, product_role, state, organisation}` (schemas.py:69-74) | Nest `person`. Add `grants[]` and `persona`. `people` has no persona column (sql/10_meta.sql:36-44; Q10) |
| 8 | GET /api/org (10.2 "owner only") | — → `{organisation, database_count, people_count, open_merges}` | shape + auth | routes_org.py:27-32 uses PrincipalDep, so members can call it today. Body is flat OrganisationOut (schemas.py:79-85) | Switch to OwnerDep. Add `open_merges` |
| 9 | GET /api/org/people | — → `[{person, product_role, state, grants[]}]` | shape | routes_org.py:35-74. GrantOut has no grant id (schemas.py:96-99) | Nest `person`. Grant items need an `id` for route 13 |
| 10 | POST /api/org/invitations | `{email, grants[]}` → `{invitation, expires_at}` | path + shape | `POST /api/org/invite`, routes_org.py:77-140. Returns 201 PersonOut; the body has `product_role` (schemas.py:102-105) | Rename. Return an invitation object, never the token (the token is only mailed: invitations.py:41-48, mailer.py:88-95) |
| 11 | POST /api/org/people/{id}/approve | — → `{person}` | shape | routes_org.py:143-162 | Wrap the result in `{person}` |
| 12 | POST /api/org/grants | `{person_id, connection_id, db_role}` → `{grant}` | path + shape | `POST /api/org/people/{person_id}/grants`, routes_org.py:165-194. It upserts on (person, connection), :176-188 | Move `person_id` into the body. Return the grant, including `access_grants.id` (sql/10_meta.sql:75) |
| 13 | DELETE /api/org/grants/{id} | — → 204 | path | `DELETE /api/org/people/{person_id}/grants/{connection_id}`, routes_org.py:197-223. Returns 204 even when nothing matched (:215-216) | Address the grant by id. A foreign or missing id gets 403 (§10.7) |
| 14 | GET /api/org/access | — → `{people[], connections[], grid[][]}` | missing | Nothing; closest is routes_org.py:35-74 | New, owner only. Cell shape is undefined (Q16) |
| 15 | POST /api/org/tables/readonly (v6) | `{connection_id, table, read_only}` → `{table, editable}` | missing | `editable_tables` has no `editable` or `marked_by` column (sql/10_meta.sql:132-139; entities.py:193-205) | Add the columns. Enforce the mark in core/edit_validator.py (§6.2; §16.3 row 13). Write an audit row (§12.4 "read-only marks"; no such action exists, logs/audit_log.py:32-51). Make marks survive introspection, which deletes and rebuilds the rows (db/introspect.py:150-151, 172-180) |
| 16 | GET /api/connections (10.3) | — → `[{id, name, origin, table_count, row_count, db_role, editable}]` "(never credentials; `editable` is false for external)" | shape + scope | routes_connections.py:48-69 lists every connection in the org with no grant filter (:53-56). ConnectionOut has kind, database_name, host and created_at; `row_estimate` is never set (schemas.py:115-132) | Members see only granted connections (§3.3 "Granted databases only"; inferred). Map `origin`, add `db_role` and `row_count`, drop the extra fields (Q17) |
| 17 | POST /api/connections | `{name, host, port, database, user, password}` → `{connection, checks[]}` "after every check in section 8.3" | shape | routes_connections.py:72-222. Request uses `database_name`/`username` (schemas.py:135-147). Response is `{accepted, checks, connection, refused_because}` (:161-165) | Rename the request fields. Response becomes `{connection, checks[]}`. Seal with ENCRYPTION_KEY (:189-191) |
| 18 | POST /api/datasets/preview | multipart file → `{columns[], inferred_types[], suggested_name, warnings[]}` | path + shape | `/plan`, routes_datasets.py:36-70. Needs a `table_name` form field (:41) and uses the upload limit (:44-46) | Rename. Take the file only. Derive `suggested_name` from the file name (Q18) |
| 19 | POST /api/datasets | multipart file + `{destination: {mode: new\|existing, connection_id?, database_name?, table_name}}` → `{dataset, created_object, rows_loaded, type_report[], reindexed}` | path + shape | `/load`, routes_datasets.py:73-189 (returns 201) | Rename. Accept `destination` (encoding is Q18). Full destination behaviour is step 5 item 4. Limit 20 per org per hour |
| 20 | GET /api/schema/{connection_id} | — → `{tables[{name, columns[], is_public, editable}]}` "at the caller's database role" | shape | routes_misc.py:55-80 returns a flat column list (ColumnOut, schemas.py:326-332) | Group by table. Add table-level `is_public` and `editable` |
| 21 | POST /api/ask (10.4) | `{question, connection_id, thread_id?, persona}` → SSE stream (10.6) | shape | routes_ask.py:70-317 returns one of five JSON shapes. Ask has `clarification_choice` and no `persona` (schemas.py:170-176) | See section 3 |
| 22 | POST /api/ask/voice | "multipart audio (max 10 MB, 120 s)" → `{transcript, confidence}`; "never auto-submitted" | deferred (step 6) | — | Contract test treatment is Q2 |
| 23 | POST /api/ask/{message_id}/clarify | `{clarification_id, option_id}` → "Resumes the SSE stream at step 6" | missing | Today's flow re-POSTs /ask with `clarification_choice` (routes_ask.py:163-175). The `clarifications` table is never written (sql/10_meta.sql:201-207) | Section 3e |
| 24 | POST /api/ask/{message_id}/feedback | `{rating, comment?}` → 204 | path + shape | `POST /api/feedback/{message_id}` with `rating` as a query parameter (routes_misc.py:85-109) | JSON body. Store `comment`; `feedback` has no such column (sql/10_meta.sql:209-216) |
| 25 | GET /api/ask/{message_id}/export | `?format=csv\|report` → "Streamed file; `report` is Workbench only" | deferred (step 6) | — | As route 22 |
| 26 | GET /api/threads | — → `[{id, title, updated_at}]`; "owner may pass `?person_id=`" | shape | routes_misc.py:29-36 returns `created_at`, own threads only (object_access.py:124-134) | Add `updated_at`; `threads` has no such column (sql/10_meta.sql:186-191). Add `?person_id=` for owners, checked against the organisation |
| 27 | GET /api/threads/{id} | — → `{thread, messages[]}` | shape | routes_misc.py:39-50 returns a list of `{id, question, created_at}` | Wrap. Messages carry no SQL (Q19) |
| 28 | POST /api/rows/correct (10.5) | `{connection_id, table, pk_column, pk_value, column, value, note}` → `{row, mode: applied\|pending, edit_id?, merge_id?, recalculated}` | path + shape | `POST /api/rows/edit`, routes_merges.py:45-162. Fields differ (schemas.py:267-287). Refusals return 200 `accepted:false` (:58-62, :76-80) | Rename the route and fields. `note` becomes required. Refusals become error statuses (Q14). Limit 120 per person per hour |
| 29 | POST /api/rows/undo (v6) | `{edit_id, note?}` → `{row, edit_id, recalculated}`. "Owner only, own edit; writes a second correction back to the recorded before value; 409 with the live value if the cell has changed since the correction (v6.1)" | missing | `edit_log.write_reversal` exists but is never called (logs/edit_log.py:67-86). `edit_log` has no `undo_of` (sql/10_meta.sql:261-275) | New. Use the conditional UPDATE of §7.2 step 5, composed in core/edit_validator.py. Add `undo_of`. Shares the correction bucket |
| 30 | GET /api/merges | — → `[{id, table, row_key, before, proposed, live, note, member, state, raised_at}]` "(owner: all; member: own)" | shape | routes_merges.py:165-200 (MergeOut, schemas.py:290-302) | Rename the fields (Q15) |
| 31 | POST /api/merges/{id}/resolve | `{decision: approve\|reject\|apply_anyway, reason?}` → `{state: merged\|rejected\|stale, live_value?}`; "409 with the live value when stale" | path + shape | `POST /api/merges/{merge_id}`, routes_merges.py:203-263. Decisions are `approve\|reject\|reraise` (schemas.py:305-307). A stale merge returns 200 with state "stale" (core/merge.py:110-131) | New path. Add `apply_anyway` (§10.5 note; Q15). Return 409 without losing the stale state (R3) |
| 32 | GET /api/health | — → `{status, models_ready, fallback_reachable, version}` | path + shape | `GET /health`, app/main.py:181-215. Body is `{status, version, env, databases, llm, models}`; 503 when degraded (:215) | Move and reshape (Q20). The Dockerfile HEALTHCHECK (Dockerfile:42-43), Makefile:17 and :21, and demo.py:124-126 must follow |

## 2. Routes to remove

§10 intro: "outside /api/ there are only FastAPI's own /docs and /openapi.json". §15.2 "Routes and shapes" and "Reindex" rows. CLAUDE.md §4 rule 2: "Do not keep the old routes alongside the new ones."

**Under /api (10 routes)**
1. `POST /api/auth/start` (auth/routes.py:70)
2. `POST /api/org/invite` (routes_org.py:77)
3. `POST /api/org/people/{person_id}/grants` (routes_org.py:165)
4. `DELETE /api/org/people/{person_id}/grants/{connection_id}` (routes_org.py:197)
5. `POST /api/connections/{connection_id}/reindex` (routes_connections.py:225)
6. `POST /api/datasets/plan` (routes_datasets.py:36)
7. `POST /api/datasets/load` (routes_datasets.py:73)
8. `POST /api/rows/edit` (routes_merges.py:45)
9. `POST /api/merges/{merge_id}` (routes_merges.py:203)
10. `POST /api/feedback/{message_id}` (routes_misc.py:85)

**Old fields and code that go with them**
- `clarification_choice` (schemas.py:174-176).
- The `X-SpeakQL-Persona` header (deps.py:110, :139-144).
- `AnswerOut.sql` and `BlockedOut.statement` (schemas.py:216, :244).
- Unused leftovers: `RetrievedTable`, `PipelineStep`, `HealthOut` and `ErrorOut` (schemas.py:179-193, :335-348).

**Outside /api**
- `GET /health` (main.py:181).
- `GET /` (main.py:218-220).
- FastAPI's defaults `/redoc` and `/docs/oauth2-redirect`. `FastAPI(...)` at main.py:111-119 does not switch them off. That they are served is FastAPI's documented default, UNVERIFIED by running (Q27).
- Keep `/docs` and `/openapi.json`.

## 3. Streaming

### 3a. How POST /api/ask changes

**Before the stream opens: plain HTTP responses with the §10.7 envelope**
1. **Body checks.** Body = `{question, connection_id, thread_id?, persona}`; `persona` has no `?`. Every model has `extra="forbid"` (schemas.py:21-22), so today a `persona` field gets a 422. Malformed bodies get 400.
2. **Step 1: who is asking and what may they use.**
   - PrincipalDep (deps.py:106-157) gives 401 or 403. `resolve_connection` (rbac.py:110-141) gives 403.
   - **New: check `thread_id`.** Today `_recent_questions` silently ignores a foreign thread (routes_ask.py:407-419). `_record_message` then appends the question to that thread anyway (:422-434), even across organisations. This breaks §4.1 step 1, "every id in the request checked".
   - `persona` comes from the body. A viewer grant forces Readout (Q10).
3. **Rate limit.** 60 per person and 600 per organisation per hour, answered with 429 and `retry_after`, plus a query_log row with `route='none'` (§10.8).
   - Today the limit is checked before step 1. A limited request gets HTTP 200 FailureOut, and the log row has route NULL and the **unchecked** body `connection_id` (routes_ask.py:87-99).
   - Recommendation: run the limit after step 1.
4. **Open the stream.** `StreamingResponse(media_type="text/event-stream")`. The wire format is not specified; recommended: `event: <name>\ndata: <json>\n\n`.

**Inside the stream**
- Use a database session opened inside the generator (R2).
- Create the `messages` row first, so `done.message_id` exists on every path. Today the no-generator path creates none (routes_ask.py:189-197). The UNAVAILABLE path creates one but never returns its id (:210-223).
- Send stage events, then exactly one terminal event, then `done`. Write query_log on every path (§4.3 invariant 2), including a crash or a client disconnect (R11).

### 3b. Pipeline steps and where each stage event is emitted

| Step (§4.1 module) | Code today | Emit `stage {step, name}` | Early exit today → v6.1 |
|---|---|---|---|
| 1 deps, rbac, object_access | deps.py:106-157; routes_ask.py:102-104 | First event once the stream opens; its checks ran before it | 401/403 stay HTTP, before the stream |
| 2 question_handler ("opens the SSE stream") | Route function routes_ask.py:70-82. Layer 1 runs here: `screen` at :111-128 (question_handler.py:79-111) | When the stream opens | Layer-1 BlockedOut (:113-128) → `blocked {rule, layer: 1}` |
| 3 context_resolver | routes_ask.py:130-133 | Before :131 | None ("Passes through unchanged") |
| 4 schema_retriever | :135-161 | Before :136 | RefusalOut at :137-144 and :151-161 → `refusal` |
| 5 clarifier (retrieval trigger) | :163-175. Today a keyword list, question_handler.py:126-169 | Before :164 | ClarifyOut (:166-172) → `clarification` |
| 6 sql_generator | Inside core/router.py `_try` at :87 and :130; called from routes_ask.py:199-203 | Needs an optional hook in `route()` | Primary unreachable → fallback (router.py:88-99) |
| 7 validator | router.py:107 and :147 | Hook | Route.REFUSED (routes_ask.py:237-247) → `blocked {layer: 2}` |
| 8 router (+ confidence trigger) | router.py:111-141. The band check (:166-169) is never called | Hook | No generator (:189-197) and UNAVAILABLE (:212-223) → `error`. CANNOT_ANSWER (:225-235) → `refusal` |
| 9 executor | routes_ask.py:249-280; executor.py:150-236 | Before :253 | Timeout (:265-268), ExecutionError (:269-271), ConnectionUnavailable (:272-277) → `error` |
| 10 visualiser | :282-286 (visualiser.py:52-95) | Before :283 | — |
| 11 explainer | :288-294 (explainer.py:55-95) | Before :289 | — (deterministic fallback at explainer.py:69-70, 80-88) |
| 12 query_log | logs/query_log.py:103-112, the `finally` of `record()` opened at routes_ask.py:106-109 | Before the terminal event (Q8) | "Must never be skipped" |

Step names already exist, in spec order, but are never sent: `STEPS` at routes_ask.py:62-67.

### 3c. Terminal events

§10.6: "One `stage` event per pipeline step, then exactly one terminal event, then `done`."

| Event: payload (verbatim) | Source today | Mapping |
|---|---|---|
| `clarification`: `{clarification_id, options[]}`, "Terminal until answered" | ClarifyOut (routes_ask.py:166-172). Options are `{label, definition}` with no id (question_handler.py:160-168) | Insert a `clarifications` row. Give each option an id |
| `blocked`: `{rule, layer, statement_kind?}`. "statement\_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired" | Layer 1: `refused_by/reason/layer/statement=None` (:122-128). Layer 2: `statement=routing.sql` (:240-247) | `rule` is the fixed rule text without its detail (section 4, L3). `layer` is 1 or 2. `statement_kind` comes only from layer 2 and only from the parsed tree: the validator already computes the node type (validator.py:141, :143, :159), so add it as a separate `Verdict` field. `Verdict.reason` must keep the detail, because test_validator.py:125-126 asserts on it |
| `refusal`: `{reason, would_need}` | RefusalOut `{reason, what_would_help}` (schemas.py:247-253) | Rename `what_would_help` to `would_need`. The text "run schema introspection on it first" (routes_ask.py:143) points at the route being removed |
| `answer`: `{headline, rows[], truncated, incomplete?, chart?, explanation, seal}` (Step 11) | AnswerOut (routes_ask.py:299-317) | `headline` is new (Q5). `rows` as today (:302). `truncated` = `result.truncated`. `incomplete` is new (Q6). `chart` is ChartOut (:305), always computed today; omit it in Readout (§4.1 step 10). `explanation` (:306). Drop `columns/source_columns/sql/route/generator/notes/mode/message_id` |
| `error`: `{code, message, retryable}` "Any step, including a timeout" | FailureOut `{reason, retryable, retry_after_seconds}`, which has no message_id (schemas.py:256-262) | Suggested codes: `no_generator` / `fallback_unavailable` (the 503 meaning), `timeout`, `execution_failed`, `connection_unavailable`. Messages are fixed sentences |
| `done`: `{message_id, latency_ms}` "Always last, on every path" | None | New. Measure latency end to end |

### 3d. The seal

§10.6: "`seal = {route, confidence, escalated, latency_ms, row_count, used_pending, truncated}`. `confidence` is null when `route` is `fallback`."

| Seal field | Today | v6.1 rule |
|---|---|---|
| `route` | `routing.route.value`, one of local, escalated, refused, cannot_answer, unavailable (router.py:35-43) | `local` when CodeT5 wrote the SQL that ran (generator name "codet5-small", sql_generator.py:152). `fallback` when Gemma wrote it, including Gemma-only answers (§5.3, §5.4; Q22) |
| `confidence` | `routing.confidence` (router.py:58-60). Includes Gemma's "structural estimate" (sql_generator.py:119-126) | CodeT5's number (sql_generator.py:241-245). null when the route is fallback |
| `escalated` | No field. Route.ESCALATED is also used when the primary generator was unreachable (router.py:88-99) | True when a CodeT5 attempt produced SQL (`routing.attempts`, router.py:51, :108) and Gemma's SQL ran. False whenever no CodeT5 is loaded (§10.6: "false ... on every answer while CodeT5 is untrained"). Step 5 later changes when escalation happens; the field stays |
| `latency_ms` | `result.elapsed_ms`, which times execution only (routes_ask.py:280, :314; executor.py:187-216) | End to end. FE A3 displays `done.latency_ms` |
| `row_count` | `result.row_count`, the count after the row cap (executor.py:231) | Same |
| `used_pending` | `includes_pending_edit = bool(result.overlay_tables)` (routes_ask.py:316) | Same value |
| `truncated` | `result.truncated` (executor.py:217) | Same; it also appears at the top level of `answer` |

### 3e. Clarify, resuming at step 6

Spec: §10.4 route 23. §4: "A clarification pauses the stream; the chosen option resumes it at step 6." §5.2: "If no clarification has been asked yet in this turn." §13.1 `CLARIFY_MAX_ROUNDS=1`. §11.1: "`clarifications` | id, message\_id, options (JSON), chosen\_option, round".

**Today**
- The client re-POSTs /api/ask with free-text `clarification_choice`.
- The whole pipeline runs again, with a second rate-limit hit and second message and log rows.
- The question becomes `"... (interpreting as: …)"` (routes_ask.py:173-175).
- The choice text skips layer 1, which screens only `body.question` (:112).
- Nothing reads or writes `clarifications`.

**Recommended**
1. **At the clarification.** Insert a `clarifications` row with options `[{id, label, definition}]`. Store what resuming needs: the resolved question, `connection_id` and `persona` (Q9).
2. **Then:** send `clarification`, stage 12 and `done {message_id}`. Log the request with outcome clarified.
3. **On `/clarify`, check first:**
   - Step 1 again: `resolve_message` (object_access.py:53-60) gives 403.
   - The clarification must belong to that message and be unanswered.
   - Re-check the live grant through `resolve_connection`.
   - Apply the rate limit (Q13).
4. **Then resume:**
   - Open a new stream with stages 6 to 12 only.
   - The generator receives the **stored** option's definition, never free text.
   - No further ask-back in this turn.
   - One terminal event, then `done` with the same `message_id`, and the request's own query_log row.
5. Step 4's retrieved schema is needed again. Either re-run retrieval silently or store it (Q9).

### 3f. Database changes the new routes need

Each change goes into sql/10_meta.sql as `ADD COLUMN IF NOT EXISTS` (the pattern at :124-127 and :253-257) and into db/entities.py, because the SQLite tests build tables from the entities (test_api.py:93). Then the step-3 database is bootstrapped. There is no Alembic (requirements.txt:10).

| Table | Change | Needed for |
|---|---|---|
| `clarifications` | Option ids inside `options`. `chosen` exists; the spec name is `chosen_option`. `round` is missing | Clarify |
| `messages` | Add `resolved_question` and `answer` JSON (§11.1) | Clarify; threads/{id} |
| `threads` | Add `updated_at` | Thread list |
| `feedback` | Add `comment` | Feedback route |
| `edit_log` | Add `undo_of` | Undo |
| `editable_tables` | Add `editable` and `marked_by` | Read-only marks |
| `query_log` | Columns per Q25 | Logging |

## 4. Every way SQL reaches a client today, and the fix

**L1. `AnswerOut.sql`**
- Where: `final_sql` is sent when `may_see_sql` allows it (routes_ask.py:310; schemas.py:215-216; rbac.py:189-191).
- Who gets it: every owner and analyst by default. Persona defaults to workbench when the header is missing (deps.py:142-144), and an owner always counts as analyst (rbac.py:128-129).
- Fix:
  - Remove the field.
  - Delete `may_see_sql` (rbac.py:189-191) and `Action.SEE_GENERATED_SQL` (rbac.py:36, :170-179).
  - Remove the import (routes_ask.py:37) and the comments (deps.py:139-141; schemas.py:7-10, :215).

**L2. `BlockedOut.statement`**
- Where: `routing.sql` (routes_ask.py:246; schemas.py:241-244).
- Who gets it: everyone, viewers included, on every layer-2 block (router.py:127-128, :136-137, :150-152).
- The tests miss it. test_permissions.py:113-117 and :135-139 never look at `statement`, so `.get("sql") is None` passes while the SQL is in `statement`.
- Fix: the blocked event carries only `rule`, `layer` and `statement_kind`.

**L3. `BlockedOut.reason`**
- Where: `routing.note`, which is `Verdict.reason`, which is the rule text plus `": " + detail` (routes_ask.py:243; validator.py:87-92).
- What the detail can repeat from the generated SQL:
  - Table names (validator.py:204-208).
  - A column name (:223-226).
  - A catalogue name (:193, :195).
  - A function name (:172, :176).
  - The first line of the parser error (:126). Whether sqlglot's first line contains statement text is UNVERIFIED.
- Who gets it: everyone.
- Fix:
  - `rule` is the fixed sentence of the `Refusal` enum (validator.py:36-48), or a code.
  - The detail goes only to query_log (`reject_reason`).

**L4. `FailureOut.reason`**
- Where: `str(ExecutionError)` (routes_ask.py:269-271). For a refusal after validation this is "refused at execution: {recheck.reason}" (executor.py:176).
- Who gets it: everyone, but in practice it cannot happen, because the same SQL was already validated.
- Fix: `error.message` is always a fixed sentence.

**L5. scripts/demo.py:104 prints `answer['sql']`**
- Who gets it: whoever runs the demo.
- Fix: remove the line and the docstring promise (demo.py:3-5).

**Checked and clean**
- `explain()` receives the SQL but never uses it (explainer.py:55-95).
- The notes contain no SQL (executor.py:220-226; validator.py:241; visualiser.py:137-141).
- Refusal and clarify texts.
- The 500 handler returns a fixed sentence (main.py:161-167).
- threads/{id} returns questions only (routes_misc.py:47-50).
- No route reads query_log.
- SQL can appear in server stdout (main.py:165; executor.py:175). That is a log, not a response.

**query_log keeps the SQL**
- `entry.generated_sql = routing.sql` is set before every exit, so blocked rows keep it too (routes_ask.py:205-208), as §12.1 asks ("Kept even when rejected").
- After an escalation only the final candidate is kept. CodeT5's SQL and score survive only in `RoutingResult.attempts`, which is never logged. That is step 5 item 5 (coding-steps.md:196).

## 5. Errors, limits and settings: today versus the spec

### Errors (§10.7)

§10.7: "One envelope: `{error: {code, message, rule?, retry_after?}}`."

| Case | Today | Target |
|---|---|---|
| Envelope | `{"detail": …}` everywhere (main.py:137, :146, :156, :166). `ErrorOut{detail, code}` is never used (schemas.py:343-348) | `{error: {code, message, rule?, retry_after?}}` |
| Malformed body | 422 (main.py:150-158) | 400, "Malformed request" |
| No session | 401 (rbac.py:75-77; texts at deps.py:99-137) | 401 envelope |
| Not yours, missing, wrong role | 403 `Denied` (rbac.py:63-72), the same sentence for missing and foreign ids (object_access.py:39-43) | 403 envelope, plus an audit row per refused object check (§12.4; §14.1). None is written today (Q24) |
| Stale merge | 200 with `state: "stale"` (routes_merges.py:263) | 409 with the live value (Q4) |
| Other 409s today | Invite to an existing account (routes_org.py:94-97). Reindex `ConnectionUnavailable` (routes_connections.py:235-236). Owner edit that is not one row (routes_merges.py:97-100). Merge on an external database (:222-223) | 409 is only "A merge or an undo whose row moved", so these need other statuses (Q14, Q16) |
| Over the size cap | 413 (routes_datasets.py:211-217) | 413 envelope |
| Validator refused | On /ask today: a blocked body. On rows/edit: 200 `accepted:false` | 422 "carries rule and layer". Never on the /ask stream (Q3, Q14) |
| Rate limited | Auth: 429 with a `Retry-After` header only (auth/routes.py:251-256, :265-268; main.py:141-147). Uploads: 429 with no header (routes_datasets.py:46, :90). Ask: 200 FailureOut (routes_ask.py:87-99) | 429 envelope with `retry_after` |
| Gemma down, no valid local SQL | 200 FailureOut (routes_ask.py:189-197, :212-223) | "503 … stated". Inside the stream it becomes an `error` event (Q3) |
| Unknown path or method | Starlette 404/405 through main.py:133-138 | Not listed in §10.7. Recommend the envelope |
| Crash | 500 with a fixed sentence (main.py:161-167) | Not listed. Keep it, as an envelope |

### Rate limits (§10.8)

| §10.8 (verbatim) | Today | Change |
|---|---|---|
| "`POST /api/ask`, `/api/ask/voice` \| 60 per person per hour, 600 per organisation per hour" | Limited.ASK, 60 per 3600 s, keyed by person (ratelimit.py:80; config.py:185; routes_ask.py:87). No organisation limit | Add an organisation bucket of 600 |
| "`POST /api/datasets` \| 20 per organisation per hour" | Limited.UPLOAD, 20 per 86400 s, keyed by person, used by both /plan and /load (ratelimit.py:81; routes_datasets.py:44, :88) | 20 per 3600 s keyed by organisation, on POST /api/datasets only |
| "`GET /api/ask/{id}/export` \| 30 per person per hour" | EXPORT 30 per hour is defined but never checked (ratelimit.py:82; config.py:187) | Wait for step 6 |
| "`POST /api/rows/correct`, `/api/rows/undo` \| 120 per person per hour" | None | New bucket shared by both routes |
| "Login flow \| Section 3.5" | Cooldown 60 s (otp.py:36). 10 per address and 30 per IP per hour (config.py:188-189). Lockout after 5, for 15 minutes (otp.py:37-38) | The values already match §3.5. Apply them to signup and login/request-otp, with the envelope |
| "A rate-limited request still writes its `query_log` row with `route = none`." | Route NULL and an unchecked `connection_id` (routes_ask.py:89-93) | `route = 'none'`, and check the connection first |

### Settings (§13.1)

§13.1: "A value may live in the code as a constant rather than an environment variable, as long as it is this value."

| §13.1 | Today | Step 3 |
|---|---|---|
| `ACCESS_TOKEN_MINUTES=15` | 30 minutes (auth/jwt_handler.py:25) | 15 |
| `REFRESH_TOKEN_DAYS=7` | 14 days (:26) | 7 |
| `JWT_ALG=HS256`; `JWT_SECRET` read as `SECRET_KEY` | Matches (jwt_handler.py:24; config.py:167) | — |
| `OTP_LENGTH=6` | Matches (otp.py:34) | — |
| `OTP_SIGNUP_TTL_SECONDS=600`, `OTP_LOGIN_TTL_SECONDS=300` | One `CODE_TTL` of 10 minutes for every code (otp.py:35). `_Pending.issued_at` is derived from it (auth/routes.py:59-61). The mail says "valid for ten minutes" (app/mailer.py:50) | Separate lifetimes per purpose. Store `issued_at` explicitly. Mail text per purpose |
| `OTP_MAX_ATTEMPTS=5`, `OTP_MAX_FAILED_CODES=5` | Five failures per address, no per-code counter (otp.py:37, :116-133) | Q12 |
| `OTP_LOCKOUT_MINUTES=15`, `OTP_RESEND_COOLDOWN_SECONDS=60` | Matches (otp.py:38, :36) | — |
| `INVITE_TTL_HOURS=168` | Matches (config.py:184) | Add to .env.example |
| `RL_ASK_PER_PERSON_HOUR=60` | `RATE_ASK_PER_HOUR=60` (config.py:185) | Keep the name |
| `RL_ASK_PER_ORG_HOUR=600` | None | New `RATE_` setting (Q13) |
| `RL_UPLOAD_PER_ORG_HOUR=20` | `RATE_UPLOAD_PER_DAY=20`, per person per day (config.py:186) | The meaning changes (Q13) |
| `RL_EXPORT_PER_PERSON_HOUR=30` | `RATE_EXPORT_PER_HOUR=30` | Keep |
| `RL_CORRECT_PER_PERSON_HOUR=120` | None | New `RATE_` setting |
| `ENCRYPTION_KEY` | None. The key is derived from `SECRET_KEY` (db/crypto.py:29, :36-43) | New required setting (section 6) |
| `CONFIDENCE_HIGH=0.63`, `CONFIDENCE_LOW=0.47` | `CONFIDENCE_THRESHOLD=0.55` (config.py:153-155) | Step 5 item 5 |
| `MAX_UPLOAD_SIZE_MB=25` | 50 (routes_datasets.py:33) | Step 5 item 4. The §15.2 "Settings" row also lists it, but step 3 item 5 names only tokens and codes |
| `CLARIFY_MAX_ROUNDS=1` | Implied | Enforce in /clarify |
| `MAX_ROWS=5000`, `STATEMENT_TIMEOUT_MS=10000` | Match (config.py:182-183) | — |
| `DB_CONNECT_TIMEOUT_SECONDS=5` | A constant, `TEST_TIMEOUT=5` (routes_connections.py:45) | — |
| `EDIT_REQUIRE_NOTE=true` | `note` is optional (schemas.py:275) | `note` is required on rows/correct |
| `MAIL_MODE`, `FRONTEND_ORIGIN`, `ALLOW_PRIVATE_DB_HOSTS`, `REQUIRE_DB_TLS`, `OVERLAY_MAX_TABLES_PER_MEMBER` | Absent or hard-coded (CORS main.py:121-127; mail switched by `SPEAKQL_ENV`, mailer.py:111-121) | Step 3 does not name them |

.env.example (lines 8-62) needs: `ENCRYPTION_KEY`, `INVITE_TTL_HOURS`, `RATE_CODES_PER_ADDRESS_HOUR`, `RATE_CODES_PER_IP_HOUR` (all three are read at config.py:184, :188-189 but missing from the file), and the new `RATE_` names. Keep the `RATE_` prefix (coding-steps.md:112).

## 6. ENCRYPTION_KEY

**What the spec says**
- §8.3: "Store | Credentials encrypted with `ENCRYPTION_KEY`; never logged, never returned by any endpoint".
- §13.1 lists `ENCRYPTION_KEY` in the Connections row with no default.
- §15.2 "Settings": today "the credential key derived from `SECRET_KEY`"; in v6.1 "a separate `ENCRYPTION_KEY`".

**Today**
- The Fernet key is `urlsafe_b64(HKDF-SHA256(SECRET_KEY, info=b"speakql/connection-credentials/v1"))` (db/crypto.py:29, :36-43).
- It seals at routes_connections.py:189-191 and unseals only at db/tenant_engine.py:142-145.
- `SECRET_KEY` also signs tokens (jwt_handler.py:79, :85-93) and keys the code hash (otp.py:73-81). Those uses stay.

**Change**
- Add `Settings.encryption_key = _require("ENCRYPTION_KEY")` (config.py:165-191).
- Pass it at routes_connections.py:189 and tenant_engine.py:144.
- Keep the HKDF mechanism, or demand a Fernet-format key (Q29).
- Update the crypto.py docstring (:13-18) and add an .env.example entry with a hint for generating one.
- Recommended: refuse to start when `ENCRYPTION_KEY == SECRET_KEY`.

**Data affected**
- Only `connections.secret_cipher` (sql/10_meta.sql:65) on rows with `kind='external'`. Only POST /api/connections writes them (routes_connections.py:183-192).
- The seed creates no external connections (scripts/seed_demo.py:35-46; grep finds no other call to `seal`).
- Host, port and database are plain columns (sql:62-64).

**What re-entering means**
- After the switch, `unseal` raises `CredentialError` (crypto.py:57-63). The engine turns it into `ConnectionUnavailable`: "this database's stored credentials cannot be read. Ask the owner to register it again." (tenant_engine.py:160-164).
- Questions on that connection then end in an `error`, which is FailureOut with `retryable False` today (routes_ask.py:272-277). The schema and connection lists still work.
- **Registering it again under the same name hits `UNIQUE (org_id, name)` (sql/10_meta.sql:67), and §10 has no route to delete or update a connection.** So the owner either uses a new name or the row is removed by hand, which is a destructive database change that needs Garv.
- A freshly bootstrapped database has nothing to re-enter.

**At startup and in tests**
- An environment without the key exits with code 2 (config.py:194-201). This includes the Backend folder's `.env` after the merge (R7).
- test_isolation.py:36-54 builds `Settings` with every field; a new field raises TypeError in the 9 tests that use it. `_RUNTIME` (:280-287) lacks the key, so `test_least_privilege_roles_are_accepted` (:295) fails if the key is required.
- test_api.py:20-23 needs a default for the key.
- The crypto tests (:256-275) accept any key string.

## 7. make reindex

**What the spec says**
- §13.4: "`make reindex` | Rebuilds a database's schema registry and index after its tables changed outside SpeakQL. New in v6.1; it replaces the reindex API route".
- coding-steps.md:110: "doing the same work for a database named on the command line".

**What the route does today (routes_connections.py:225-239)**
- Checks the organisation.
- Builds the engine with `engines.tenants.read(connection)`; `ConnectionUnavailable` becomes 409.
- Calls `introspect(session, engine, id, only_schemas=_schemas_for(connection))`. `_schemas_for` returns `("org_<id>",)` for an upload connection and None otherwise (:242-248).
- Returns a summary.

**What the target must run**
- A new script, `scripts/reindex.py <connection id | name>`, built like scripts/seed_demo.py:55-104: `load()`, `Engines`, `SessionFactory.begin()`, `introspect`, then `dispose()`.
- Makefile: `reindex:  ## …` running `$(COMPOSE) exec -T api python scripts/reindex.py $(DB)`, and add `reindex` to `.PHONY` (Makefile:6-7).
- It runs inside the api container, which has the runtime DSNs and keys but never the owner DSN (docker-compose.yml:64-67).
- In PowerShell, without make: `docker compose -p <project> exec -T api python scripts/reindex.py <arg>`.
- Move `_schemas_for` out of routes_connections.py, because the route is deleted.

**Two traps**
1. **It wipes the public flags.** `introspect` deletes and rewrites the connection's `schema_registry` and `editable_tables` rows (db/introspect.py:150-151), with `is_public=False` (:168).
   - Today's route therefore leaves a viewer with no tables (rbac.py:218-221); only seed_demo puts the flags back (seed_demo.py:52, :96-99).
   - Read-only marks would be wiped the same way.
   - The script must snapshot and restore both for objects that still exist.
2. **The "index" lives in the API process, not on disk.** It is cached in memory, keyed by table and column names (core/schema_retriever.py:225-233).
   - The running API rebuilds it on the next question when names change.
   - A separate script cannot refresh it.
   - A change to descriptions alone is not picked up until the API restarts.

**Naming the database**
- Connection names are unique only within an organisation (sql/10_meta.sql:67).
- `database_name` is not unique: every organisation's upload connection is "speakql_uploads" (routes_datasets.py:199-202).
- So take a connection id, or a name plus the organisation's domain, and refuse an ambiguous match while listing the candidates (Q28).

## 8. Tests

**pytest settings.** pytest.ini:1-5 sets `--strict-markers` with no markers registered. There is no conftest. `make test` is `docker compose exec -T api pytest` (Makefile:62-63) and runs against the image's copy of the code (R14).

### What changes in each file

**test_api.py: 23 of 25 tests change** (SQLite, runs anywhere). Unchanged: `test_no_token_is_401` (:201) and `test_a_garbage_token_is_401` (:205).
- Helpers to rewrite:
  - `sign_in` (:123-131) uses /start, /verify and `as_owner`.
  - `_code_for` (:114-120).
  - `_invite` (:387-400) expects /org/invite with 201.
  - The `RateLimiter` arguments (:105-107, :369-371).
  - Direct use of `_PENDING` (:254, :375, :377).
- Health test (:136-141).
- Ask tests (:272-318) send no `persona` and call `.json()` on what will be a stream. Line :318 asserts `statement is None`.
- Every `["detail"]` assertion moves to the envelope: :186, :234, :339, :357, :442, :455, :478.
- `"/api/org"` returns the id nested under `organisation` (:295, :535). Connections `kind` becomes `origin` (:542).

**test_corrections.py: all 6 change** (Postgres, harbor_dw).
- `/api/rows/edit` (:258) and its fields.
- `landed`/`edit_log_id`/`merge_request_id` become `mode`/`edit_id`/`merge_id`.
- The ask call (:320-326) becomes a stream with `seal.used_pending`.
- The merge decision (:336, :358) moves to `/resolve`.
- The stale test (:346-363) must expect 409 (§10.5).

**test_ingestion.py: 4 of 5 change.** Unchanged: `test_commas_and_day_first_dates_are_coerced_not_refused` (:243).
- `_upload` (:179-185) sends a `table_name` form field.
- /plan becomes /preview (:193, :211; assertions on `table_name`/`row_estimate`/`columns` at :197-200).
- /load becomes /api/datasets (:220, :270; `rows` becomes `rows_loaded` at :223; `connection_id` at :233 has no v6.1 field).
- Schema shape (:233-236, :276-280); `origin` (:274); the ask becomes a stream (:285-289).

**test_permissions.py: 8 of 9 change.** Unchanged: `test_only_an_owner_sees_the_people_list` (:155).
- The persona header becomes a body field (`_headers`/`_ask`, :80-91).
- `sql` assertions at :110, :123, :132, :139 become "absent everywhere". The analyst test (:120-123) is reversed by §3.6 and §16.3 row 18.
- `columns` (:103) has no equivalent in §10.6 (Q5).
- Invite paths (:147, :150) and the grants path (:162-168).

**Files without HTTP calls**
- Settings fields affect test_isolation.py (:36-54, :280-287); test_privileges.py:230-237 accepts a field named `encryption_key`.
- test_validator.py:125-126 needs `Verdict.reason` to keep its detail.
- test_models.py:266-308 calls `route()` and the `Route` enum, so the router's API must not change apart from an optional hook.

### The two new tests (coding-steps.md:116)

**Contract test**
- Holds a constant list of the 32 §10 routes (method, path template), with voice and export marked as deferred to step 6 and asserted absent (Q2).
- Builds the set of (method, path) pairs from `app.routes` and requires it to equal that list under /api.
- Outside /api, the only paths allowed are `/docs` and `/openapi.json`, plus `/docs/oauth2-redirect` if Garv keeps it (Q27).
- Checks field names (§10 gives no types) of requests and responses through `app.openapi()`. Each SSE event needs its own pydantic model in schemas.py so its fields can be compared with §10.6.
- Runs on SQLite, with the environment set up as in test_api.py:20-23.

**No-SQL test**
- Uses a stub generator, as in test_permissions.py:33-41, that returns sentinel statements:
  - A valid SELECT containing `zz_sql_sentinel` (answer path).
  - `DELETE … zz_sql_sentinel` (blocked; assert `statement_kind == "DELETE"`).
  - `SELECT … FROM zz_sentinel_table` (unknown table; the rule must not repeat the name).
  - `SELECT 1/0 AS zz_sentinel …` (error path).
  - An empty result (refusal).
  - A question containing "best" (clarification, followed by /clarify).
- Captures the raw text of every HTTP body and the whole SSE stream, for both personas and all three roles. Also captures `/api/threads`, `/api/threads/{id}`, `/api/merges`, `/api/health` and the 400/403/404 bodies.
- Asserts that neither the sentinel nor the stub's SQL appears anywhere.
- As a positive control, asserts that `query_log.generated_sql` equals the stub's SQL.
- Needs Postgres because the answer path executes (harbor_dw, as in test_permissions.py:28).

**Also recommended:** tests for each new route (undo 409, read-only enforcement, access grid, clarify resume, owner-only `/api/org`, refresh shape).

## 9. scripts/demo.py

- Health check (:124-126): use `/api/health` and print `status`, `models_ready` and `fallback_reachable`.
- Sign-in (:77-87): call `/api/auth/login/request-otp` and check `sent`, then `/api/auth/login/verify`.
- `call()` (:62-63): the error body is the §10.7 envelope, not `detail`.
- Connections (:129-134): there is no `database_name`, so line 134 would raise KeyError. Print `name` and `origin`.
- Ask (:136-139):
  - Send `persona` (add a `--persona` option).
  - Read the stream with urllib, line by line: `event:`/`data:` pairs, ending on `done`.
  - Print the stage names as they arrive, then the terminal event:
    - answer: headline, first 5 rows, explanation[:160], seal and `incomplete`.
    - blocked: `rule`, `layer`, `statement_kind`.
    - refusal: `reason`, `would_need`.
    - clarification: the options; an optional `--choose N` posts to `/clarify` and prints the resumed stream.
    - error: `code`, `message`, `retryable`.
  - Then `done.latency_ms`.
- Delete line 104 (the SQL) and the "show the SQL" docstring (:3-5).
- `code_from_logs` (:66-74) runs `docker compose logs api` with no project name, in the checkout's folder (:28). It needs `COMPOSE_PROJECT_NAME` or a `--project` option, or use `--code`. The regex still matches mailer.py:58.
- `--base` already exists (:121).
- Whether to add the eight §11.4 probes to `QUESTIONS` (:30-40) is optional; it would help the curl "Done when".

## 10. Open questions for Garv

Each has the section references and a recommended answer. **(B)** marks the ones that block the contract or the "Done when"; the rest can take the recommendation unless Garv objects.

**Q1. (B) Which routes need no session? (§10 intro; §10.7 401)** Read literally, only signup, the login code request and health are exempt.
- Recommend also exempting auth/verify and login/verify, which create the session, and refresh, which is authenticated by the refresh token.
- Logout requires an access token.
- /docs and /openapi.json stay open.

**Q2. (B) The contract test versus voice and export.** Step 3 says "every route in §10 exists" (coding-steps.md:116) and also defers voice and export (:108).
- Recommend marking the two as deferred and asserting they are absent.
- No stub routes: a 501 is not in §10.7, and CLAUDE.md §4 rule 6 forbids faked answers.

**Q3. (B) HTTP status codes versus stream events (§4.1 steps 1, 2 and 8; §6.4; §10.6; §10.7).**
- 400, 401, 403 and 429 are HTTP responses with the envelope, before the stream opens.
- After that, everything is an event. A validator refusal is `blocked`, never 422 on /ask. "Gemma down and no valid local SQL" becomes `error {code: "fallback_unavailable", retryable: true}`.
- `code` values are stable snake_case strings shared by the envelope and the `error` event. §10.7 names none. §16.2 says Revision 5's codes carry over, but Revision 5 is not in docs/.

**Q4. (B) What a 409 body looks like (§10.5; §10.7).** The envelope has no field for the live value, and resolve lists `stale` and `live_value?` in its response.
- Option A (recommended): every non-2xx response uses the envelope, and a 409 adds `error.live_value`.
- Option B: resolve's 409 body is `{state: "stale", live_value}`, and undo uses the envelope with `live_value`.
- Also: 422 "carries rule and layer", but the envelope has no `layer` field. Add `error.layer`?

**Q5. (B) The answer event's shapes (§10.6; §4.2; §3.6).**
- `rows[]` loses the column names, and there is no `columns` field. Recommend rows as objects keyed by column name.
- `headline`: recommend the value itself when the result is one number; otherwise the chart's top label and value; otherwise "N rows".
- `chart`: today's ChartOut fields, omitted in Readout.
- `explanation`: always present (the deterministic fallback exists).
- Encoding of Decimal and date values (how they are serialised today is UNVERIFIED).
- Separately: §4.2 chart types (donut, scatter, diverging bars, bars "up to 12") differ from the code's set and its 25-category cap (visualiser.py:49, :52-95). No step names this work.

**Q6. (B) "Incomplete" (§4.4; §7.1; §10.6 "`incomplete = {excluded_rows, column}` when rows were left out of an aggregate"; §11.4; coding-steps.md:119).**
- Today there is only a note about NULL cells in the returned rows (visualiser.py:120-141). A single SUM has none, so the §11.4 probe (1,083 with three cells to fill) cannot produce `incomplete`.
- It needs new logic: a companion query built from the validated tree (same FROM/JOIN/WHERE plus `col IS NULL`), checked again by `validator.validate`, and run under speakql_ro with the same overlay.
- "Cells to fill" also needs table, primary-key column and key value, which neither the event nor `rows[]` carries.
- Decide: build it in step 3, and whether to extend the contract.

**Q7. (B) `done` has no `thread_id` (§10.6; §14.2 step 12).** After a first question without `thread_id`, the client cannot name the thread for a follow-up.
- Recommend adding `thread_id` to `done`, which changes the contract, or relying on GET /api/threads.

**Q8. Which stage events are sent (§10.6; §4).**
- One per step actually reached, sent when it starts, in order.
- Stages 1 and 2 when the stream opens.
- Stage 7 once, even when Gemma's SQL is validated again.
- Stage 12 after the log row is committed and before the terminal event.
- /clarify sends stages 6 to 12.
- Names from `STEPS` (routes_ask.py:62-67).

**Q9. Clarify details (§10.4; §11.1; §13.1).**
- Store the resolved question, `connection_id` and `persona` with the clarification.
- Options are `{id, label, definition}`.
- A second answer to a clarification, or a clarification belonging to another message, gets 403. An unknown `option_id` gets 400.
- /clarify counts as an ask for the rate limit.
- Keep the same `message_id`.
- Re-run retrieval silently, or store the schema text.

**Q10. Persona (§3.6 "Default for | Viewer grants (cannot change)"; Frontend test 69; §11.1 `people.persona`).**
- A viewer asking for Workbench is quietly switched to Readout, not refused with 403.
- `/me` returns Workbench if the person is an owner or holds any analyst grant, otherwise Readout. There is no column today and no route that sets it.

**Q11. (B) Signup and verify (§3.4; §10.1).**
- Recommended mapping:
  - `first_user`: a company domain with no organisation yet.
  - `personal`: the free-mail personal workspace path.
  - `domain`: the company domain.
  - `organisation`: the organisation's name when joining or invited.
  - `grants`: the invitation's grants.
- `role_choice` is `"setting_up"` or `"joining"`.
- Statuses:
  - Today `invite_required` returns 200 and sends no code (auth/routes.py:120-124). Recommend 403.
  - Blocked or invalid addresses get 400 today (:117-118). Recommend 403.
  - The "joining" dead end gets 400 today (:311-319). Keep 400.
  - Signup for an address that already has an account turns into a sign-in today (:98-112). Recommend 400 `already_registered`.

**Q12. Login (§3.5; §10.1).**
- `sent: true` for any well-formed address, sending a code only to an active account, so accounts cannot be discovered.
- `resend_after` is in seconds.
- A wrong code stays 400. A lockout becomes 429 with `retry_after`.
- Keep today's count of wrong entries per address (otp.py:116-133); it satisfies both "attempts per code" and "failed codes in a row".
- Let a pending person read `/me` (today rbac.py:85-86 refuses them).

**Q13. Rate-limit names and buckets (§10.8; §13.1).**
- Keep `RATE_ASK_PER_HOUR`, `RATE_EXPORT_PER_HOUR` and `RATE_CODES_*`.
- Add `RATE_ASK_PER_ORG_HOUR=600` and `RATE_CORRECT_PER_HOUR=120`.
- `RATE_UPLOAD_PER_DAY` changes both its unit and its key. Recommend renaming it `RATE_UPLOAD_PER_ORG_HOUR=20`.
- Ask and voice share one bucket; correct and undo share one; /clarify counts as an ask; preview does not count.
- Note: §15 phase 7 lists rate limits as P2, but step 3 item 5 includes them.

**Q14. (B) Corrections (§6.2; §6.4; §7.2; §10.5).**
- A viewer gets 403.
- Other refusals by the edit validator (not editable, read-only, external, wrong key, wrong type, more than one row) get 422 with `rule` and layer 4.
- `table` is a bare name in schema `public`, but uploads live in schema `org_<id>` until step 5 (routes_datasets.py:102), so also accept "schema.table".
- `value` is a string or null. `note` is required.
- `recalculated` is undefined. Recommend a boolean meaning "re-run the open answer".
- `edit_id` is the `edit_log` id, which undo takes. `merge_id` is the merge request id.
- `row` is read back under speakql_ro.

**Q15. Merges (§7.4; §10.5; §11.3; coding-steps.md:190).**
- Implement `apply_anyway` now (raise a new request against the live value and approve it), or leave it to step 5. Today `reraise` only raises (routes_merges.py:236-245).
- Rejecting a stale request is refused today (core/merge.py:190-192).
- Approving a request that is not open returns 200 with the old state (merge.py:103-105).
- `member` is `{id, email}`. `row_key` is "pk_column=pk_value". The list includes every state.

**Q16. (B) Organisation objects (§3.2; §10.2).**
- A grant item is `{id, connection_id, connection_name, db_role}`.
- A grid cell is "analyst", "viewer" or null, with owners analyst on everything.
- An invitation is `{id, email, grants}`, never the token.
- Approving an active person is a no-op. `suspended` is not in §11.1.
- Granting again updates the same row (`UNIQUE` at sql/10_meta.sql:82).
- Inviting an address that already has an account is 409 today (routes_org.py:94-97); recommend 400.

**Q17. Connections (§8.1; §10.3; §11.1).**
- `origin`: internal becomes hosted, uploaded becomes upload, external stays external.
- `editable` is true for a hosted database where the caller is an analyst.
- `row_count` has no source today: use an estimate or null.
- A failed registration returns 200 with `connection: null` and the failed checks. `checks[]` items are `{check, passed, detail}`.

**Q18. Uploads in step 3 (§8.2; §10.3; coding-steps.md:194).**
- Send `destination` as a JSON string in a form field.
- Honour only the organisation's own upload area until step 5, and refuse any other destination with 400.
- Preview is not rate limited.
- Success status 201 or 200 (the spec says neither).

**Q19. Threads (§3.3 "Own organisation only" versus object_access.py:46-60 and :54-56).**
- An owner can list and open members' threads within the organisation.
- `messages[]` items are `{id, question, resolved_question, answer, created_at}`, never `sql`.

**Q20. (B) Health (§10.5; §13.3 "`/api/health` returns 200").**
- `status` is "ok" or "degraded".
- `models_ready` is `{generator, retriever}`; step 2's "Done when" expects both shown (coding-steps.md:87).
- `fallback_reachable` is a boolean, probed on each call. Note: `app.state.llm` is decided once, at startup (main.py:84-86).
- `version`.
- Always 200, where today a degraded check returns 503 (main.py:215).

**Q21. A contradiction: "Delete all orders from last year".**
- §6 gives layer 1 "A question asking for credentials or destruction".
- §6.4, §11.4 and Frontend B say "Blocked at layer 2" with "DELETE refused".
- The `_DESTRUCTIVE` pattern (question_handler.py:53-55) blocks it at layer 1 today.
- Also, CLAUDE.md §4 rule 3 and §2.3 keep safety rules in the two validators, yet layer 1 lives in question_handler.py.
- Garv chooses. A layer-2 block depends on the model actually emitting a DELETE (UNVERIFIED).

**Q22. Answers when only Gemma runs (§5.3; §5.4; §10.6).**
- Seal: `route "fallback"`, `confidence null`, `escalated false`. Today the code reports "local" with Gemma's estimate (routes_ask.py:185-187; sql_generator.py:119-126).
- If CodeT5 crashes or times out (router.py:88-99), is that `escalated`? §4.4's trigger list does not include it. Recommend false.

**Q23. Invalid CodeT5 SQL with Gemma unreachable.**
- §4.1 step 8 says 503, stated to the person. Today it is blocked and carries CodeT5's SQL (router.py:130-137).
- Recommend an `error` event. The router must tell "unreachable" apart from "refused" (:131). Now, or in step 5?

**Q24. An audit row for every refused object check (§12.4; §14.1).**
- None is written today (rbac.py:63-72; object_access.py:42-43).
- A raised `Denied` rolls the request back (deps.py:78-80), so the row must be written in its own committed session.
- In step 3, or later?

**Q25. query_log in step 3 (§12.1; §10.8).**
- `route = 'none'` is required now.
- Recommend also adding persona, clarified, used_pending, resolved_question, valid/reject_reason/reject_layer and mode.
- Leave exported and the token counts for later.
- Switching `route` to local/fallback/none changes the vocabulary of existing rows (router.py:35-43).

**Q26. Columns from §11.1 (section 3f), which is not on step 3's reading list.** Confirm they belong to step 3.

**Q27. FastAPI's extra pages.** Set `redoc_url=None` and `swagger_ui_oauth2_redirect_url=None` (main.py:111-119).

**Q28. make reindex.** Its argument is a connection id, or a name plus the organisation's domain. It runs through `exec` in the api container.

**Q29. ENCRYPTION_KEY.** Any string passed through HKDF, or a Fernet key? Required at startup, and must differ from `SECRET_KEY`.

**Q30. Invitations create the person when the invitation is sent (routes_org.py:119-128).** §3.5 says "redeemed in the same transaction that creates the account". §15.2 does not list this, so leave it unless Garv says otherwise.

**Q31. README.md routes table.** It goes stale. Leave it to step 7 (coding-steps.md:221)?

## 11. Risks

### 11a. Starting containers from Backend-step3: the effect on step 2

**What the files say (read, not run)**
- **Shared project name.** docker-compose.yml:18 fixes `name: speakql-backend`. Any compose command run from the worktree without `-p` or `COMPOSE_PROJECT_NAME` addresses step 2's project. This assumes Backend's compose file has the same name, which is UNVERIFIED because Backend was not read.
- **Volumes and images.**
  - The named volumes `speakql_pgdata` (db, :50) and `speakql_ollama` (llm, :142) are not external (:145-147), so they belong to the project.
  - `api`, `bootstrap` and `trainer` are built from `.` with no `image:` (:58-61, :89-92, :107-110). Image tags would be `<project>-<service>` (Compose naming, UNVERIFIED).
- **Checkpoints.**
  - The api mounts `./ml/checkpoints` read-only (:74). From the worktree, that is the **worktree's own copy** (section 0), never step 2's folder.
  - The trainer mounts `./ml` read-write (:126), but only with `--profile train` (:111).
- **Ports and .env.**
  - Default ports are 5432, 8000 and 11434 (:48, :69, :140), overridable through DB_PORT, API_PORT and LLM_PORT.
  - api, bootstrap and trainer all need `.env` (:62-63, :94-95, :112-113), and the worktree has none.
- **Bootstrap.** It re-applies 10_meta.sql, **truncates and reloads both warehouses** (bootstrap.sh:10-11, :90-91) and re-introspects (seed_demo.py:93-99).
- **Makefile.** `make test` runs inside whichever api container is up (Makefile:62-63). `make clean` is `down -v` (:68-69).
- **Demo.** It reads `docker compose logs api` in its own checkout folder (demo.py:28, :66-74).
- **Step 2.** Step 2 runs every training pair against northwind_dw (coding-steps.md:74). Whether it trains on the host (Makefile:37-41) or in the trainer container (scripts/train_all.sh:4-5) is UNVERIFIED.

**If step 3 used the default project name**
- `up --build` rebuilds step 2's api image from step-3 code and recreates its api container, and the db container too if its configuration differs.
- Bootstrap truncates and reloads northwind_dw while step 2 is generating pairs. Pairs are kept only if they return rows, so they would be dropped. The data would also be regenerated for a different "day before bootstrap" (§11.4).
- Tests would run in the wrong container and write into step 2's speakql_meta and harbor_dw.
- `down -v` would delete step 2's database volume.

**Safe procedure (needs Garv's OK)**
1. **Look first, read-only.** Run `docker compose ls`, `docker ps` and `docker volume ls` and note step 2's containers and volumes. Run `docker compose -p speakql-step3 config` to confirm the step-3 names, ports and mounts. Per Docker's documentation, `-p` beats `COMPOSE_PROJECT_NAME`, which beats `name:`; this was not run here.
2. **Create `Backend-step3/.env` from .env.example.** It is gitignored (.gitignore:2) and never baked into the image (.dockerignore:4-6). Do not copy or read Backend/.env. It holds:
   - New `SECRET_KEY` and `ENCRYPTION_KEY`.
   - `COMPOSE_PROJECT_NAME=speakql-step3`, `DB_PORT=5433`, `API_PORT=8001`.
   - For Gemma, one of:
     - `COMPOSE_LLM_ENDPOINT=http://host.docker.internal:11434`, which reuses step 2's Ollama if it is running (UNVERIFIED). No download, but extra load on it (compose comment at :33-37).
     - A step-3 `llm` service with its own volume. That is a ~3 GB download step 3 does not call for, so it needs Garv's OK.
3. **Start and bootstrap only the step-3 project.** `docker compose -p speakql-step3 up -d --build db api`, then `docker compose -p speakql-step3 run --rm bootstrap`. This bootstraps a fresh step-3 volume only.
4. **Test.** Rebuild, then `docker compose -p speakql-step3 exec -T api pytest`, and `... pytest tests/test_privileges.py -v`.
5. **Demo.** `python scripts/demo.py --base http://localhost:8001`, with `COMPOSE_PROJECT_NAME` set or `--code`.

**Never do these**
- `make clean` or `down -v` without `-p speakql-step3`.
- `--profile train`.
- Any compose command from the worktree without the project name.

**Afterwards.** `docker compose -p speakql-step3 down -v` deletes only step 3's volume. It is still destructive, so it needs Garv's OK.

### 11b. Other risks

**R2. A database session inside a stream.**
- With FastAPI 0.115.6 (requirements.txt:5), the cleanup code of a dependency with `yield` runs before a StreamingResponse body is sent. This comes from FastAPI's release notes for 0.106 and later and is UNVERIFIED here.
- That means `get_session` (deps.py:72-82) would commit and close before the stream runs.
- Open a session inside the generator from `request.app.state.sessions` (db/session.py:16-38), and resolve the connection again there.

**R3. A raised exception rolls back what was written (deps.py:78-80).**
- Raising 409 on a stale merge would lose the stale state and its audit row (merge.py:110-122).
- Audit rows for denied ids would be lost.
- The query_log FAILED row from `record()` is written and then rolled back by the re-raise (query_log.py:98-112).
- So: return 409 responses instead of raising them, and write audit and log rows in their own committed sessions.

**R4. Each schema change touches three places.** sql/10_meta.sql, db/entities.py, and a bootstrap that only the step-3 project may run.

**R5. "Incomplete" is new logic (Q6).** The "Done when" may only be met in a weak form.

**R6. Low confidence needs CodeT5 and Gemma.**
- The step-3 api loads the copied checkpoints, whose training run is UNVERIFIED.
- Gemma must be reachable when the API starts (main.py:84-86).
- Step 3's "Done when" allows showing the other four outcomes and saying so.

**R7. Merging step 3.**
- The Backend folder's `.env` will lack `ENCRYPTION_KEY`, so its API exits until it is added (config.py:194-201).
- External connections must be registered again, and the unique-name constraint gets in the way (section 6).

**R8. Merge order with step 2.**
- No `v61/2-training` branch exists, and the Backend folder is on `Backend`.
- Step 2 edits db/introspect.py and ml/synth.py (coding-steps.md:74); step 3's reindex also touches introspection.
- ml/ imports `core.validator` and `core.router` (section 0). Keep `validate()`, `Verdict` and `route()` backward compatible.
- Merging into `Backend` happens in the Backend folder, so it should wait until step 2 is committed. Garv decides the order.

**R9. 41 of the 45 HTTP tests change.** Each change must be listed with its section (CLAUDE.md §5.4). The analyst-sees-SQL test is reversed by the spec, not weakened.

**R10. The contract gets locked in.** Shapes chosen now for objects §10 leaves undefined become the frontend's contract: step 4a updates api/contract.js (coding-steps.md:132), and §2.3 makes schemas.py the only definition.

**R11. The client disconnects mid-stream.**
- The generator is closed at a `yield`, so the log row must be written in `finally` (§4.3 invariant 2).
- How Starlette handles a disconnect for a synchronous generator running in its thread pool is UNVERIFIED.

**R12. SQL leaking through text.**
- Validator details (L3).
- Gemma's explanation is model output. Its prompt says "No SQL" (explainer.py:44) and it never sees the generated SQL, but it could still write SQL-like text of its own. The sentinel test checks only the generated statement.

**R13. Every command is typed by hand.** `make` is not installed (CLAUDE.md §6) and the Makefile passes no `-p` (Makefile:4). Commands are typed out, and one forgotten `-p` hits step 2.

**R14. Tests run the image's copy of the code.**
- `make test` uses what `COPY . .` put in the image (Dockerfile:34). Only the checkpoints are mounted (compose :74), and compose watch ignores `tests/` (:83).
- Rebuild the step-3 api before every test run.

**R15. Machine load.** A second Postgres and a second API (§13.5: about 2.2 GB for the API) run beside step 2's training. The machine's capacity is UNVERIFIED.


---

# Verification against the spec (corrections)

CORRECTIONS TO THE STEP 3 GAP ANALYSIS (verified against docs/backend-spec-v6.1.md; code read only in Backend-step3)

WRONG

1. Clarification stream order (section 3e, step 2)
- Analysis: "Then: send `clarification`, stage 12 and `done {message_id}`." This also contradicts its own Q8: "Stage 12 ... before the terminal event."
- Spec §10.6: "One `stage` event per pipeline step, then exactly one terminal event, then `done`." `clarification` is a terminal event ("Step 5 or step 8 asks back. Terminal until answered").
- Required order: stage 12, then clarification, then done.
- Severity: wrong.

2. When the explainer fails (section 3b row 11; Q5 "explanation: always present (the deterministic fallback exists)")
- Spec §4.1 step 11, On failure: "Answer sent without explanation, logged".
- But §10.6 lists `explanation` with no `?`: "`{headline, rows[], truncated, incomplete?, chart?, explanation, seal}`".
- The analysis settles this spec contradiction silently, in favour of a substitute explanation that §4.1 rules out. It should be a question for Garv.
- Severity: wrong.

3. Q27, and the contract test allowing "/docs/oauth2-redirect if Garv keeps it"
- Spec §10 intro: "outside /api/ there are only FastAPI's own /docs and /openapi.json."
- The spec already answers this: /redoc and /docs/oauth2-redirect must not be served. The allowance in the contract test is wrong.
- Severity: wrong.

4. Rate-limiting /clarify (section 3e step 3; Q9; Q13 "/clarify counts as an ask")
- Spec §10.8 limits only "`POST /api/ask`, `/api/ask/voice` | 60 per person per hour, 600 per organisation per hour". /api/ask/{message_id}/clarify is not listed.
- This limit is invented.
- Severity: wrong.

5. Q9: "An unknown `option_id` gets 400"
- Spec §10.7: "403 | No grant, wrong role, or an object that is not yours. Also used for an object that does not exist, so ids cannot be probed."
- Spec §10 intro: "Every route that takes an identifier checks it belongs to the caller first."
- Severity: wrong. This is in doubt, because option_id sits inside a clarification that has already been checked.

MISSING

6. Chart and confidence in Readout (section 3c answer row; Q5 "omitted in Readout")
- §4.1 step 10 ("rows only (Readout)") and §10.6 `chart?` support omitting the chart.
- But docs/frontend-v6.1-changes.md:65 (test 65) says: "The chart and the confidence return without re-asking". Line :63 (test 63) says: "Readout hides the chart and the confidence".
- If the server omits `chart` in Readout, switching to Workbench cannot restore it without asking again.
- Inferred: `seal.confidence` must still be sent in Readout. A null would wrongly signal fallback (§10.6: "`confidence` is null when `route` is `fallback`").
- This contradiction is not raised.
- Severity: missing; it blocks the step 4a contract.

7. No query_log row for corrections
- Spec §12.1: "mode | read or correct".
- Spec §12: "Every accuracy figure in the report is computed over `mode = 'read' AND used_pending = false`."
- Today only routes_ask.py writes query_log (routes_ask.py:89, :106; grep finds no other writer).
- Q25 adds the `mode` column, but no row from rows/correct or rows/undo.
- Severity: missing.

8. query_log.confidence on answers written only by Gemma
- Spec §12.1: "The CodeT5 number from section 5.1 whenever CodeT5 ran ... NULL only when CodeT5 did not run."
- routes_ask.py:205 stores `routing.confidence`. With no CodeT5 that is Gemma's "structural estimate" (sql_generator.py:119-126).
- The analysis fixes this for the seal (3d) but not for query_log. Step 5 item 5 (coding-steps.md:196) covers only the escalation case.
- Severity: missing.

9. Log rows and tests for other limits and refusals
- §14.1: "Rate limits | Ask, upload, export ceilings | 429 with retry window, log row still written".
- §10.8: "A rate-limited request still writes its `query_log` row with `route = none`."
- The analysis logs only the ask case, and its test plan has no rate-limit test.
- §12 says "Every request writes exactly one `query_log` row on every path, including rejections ...". The analysis does not say whether a 400 or 403 on /ask or /clarify writes a row. Today query_log.person_id is NOT NULL (sql/10_meta.sql:234), so a 401 cannot be logged.
- Severity: missing.

10. Q15 merges: questions the spec answers
- Analysis: "Rejecting a stale request is refused today (core/merge.py:190-192)", stated without a target. Verified: merge.py:190-192 returns NOT_FOUND unless the state is open.
- Spec §7.4 step 4: "From stale the owner can reject (the member is told why) or apply anyway".
- Spec §11.3: "stale | ... | rejected, or apply_anyway".
- Not mentioned anywhere: §10.5 "apply_anyway ... Allowed only on a stale request."
- Who does apply_anyway, and when, is answered in coding-steps.md:190 (step 5 item 2): "No row: the request becomes stale, and the API returns 409 with the live value. Apply anyway follows §10.5. Undo uses the same check." The §15.2 Staleness row agrees: "`core/merge.py`, including apply_anyway against section 10.5".
- The "Not step 3" table leaves this item out, while route rows 29 and 31 and section 5 place the stale 409 and the undo check in step 3. The overlap is not noted.
- Severity: missing.

11. GET /api/connections (route row 16; Q17)
- Row 16's change list leaves out `editable`. ConnectionOut has no such field (schemas.py:115-132). §16.1 names "`editable` in the connection list".
- Q17's `origin` values are answered by §11.1: "`connections` | ... origin (hosted / external / upload)".
- Q17 says "editable is true for a hosted database". But §8.1 lists "every upload" under "Hosted by SpeakQL", and §10.3 says only "`editable` is false for external". So origin `upload` must be treated as hosted.
- Severity: missing.

12. A foreign table on the ask path
- §6.4: "A table from another company | Layer 2, registry | Blocked, 403 logged".
- The analysis does not say what "403 logged" means for a layer-2 `blocked` event.
- Severity: missing.

13. Preview response (route row 18)
- §10.3: "`{columns[], inferred_types[], suggested_name, warnings[]}`".
- Today: `{table_name, delimiter, row_estimate, columns[{original, name, data_type, renamed, fell_back_to_text}], warnings}` (routes_datasets.py:56-70).
- Not listed: a separate `inferred_types[]`, and dropping table_name, delimiter and row_estimate.
- Severity: missing.

14. Upload response (route row 19)
- §10.3: "`{dataset, created_object, rows_loaded, type_report[], reindexed}`".
- Today: `{created, connection_id, dataset_id, rows, warnings, reindexed, queryable_now}` (routes_datasets.py:178-189).
- Row 19 lists no response change. Nothing today produces `type_report[]` (§8.2: "Every text fallback is reported, not hidden").
- Severity: missing.

15. Where the low-confidence assumption comes from
- §4.4: "Low confidence | ... | Amber strip stating the assumption".
- docs/frontend-v6.1-changes.md:59 (test 44): "assumption stated".
- §10.6 has no field that carries an assumption. Not raised.
- Severity: missing (a spec gap).

16. Merge items have no column
- §10.5: "`[{id, table, row_key, before, proposed, live, note, member, state, raised_at}]`".
- Q15 makes row_key "pk_column=pk_value", which drops the column (today MergeOut.column_name, schemas.py:296). An item then cannot name its cell.
- Severity: missing (a spec gap).

MINOR

17. Q12: one counter for code attempts and lockout
- §13.1 has two settings: "`OTP_MAX_ATTEMPTS=5`, `OTP_MAX_FAILED_CODES=5`".
- §11.1 has two stores: "`otp_codes` | ... purpose (signup / login), code_hash, expires_at, attempts" and "`otp_attempts` | email, failed_count, locked_until".
- With both at 5 the behaviour coincides: success resets the count (otp.py:136-142) and the code dies at lockout (auth/routes.py:166). But the two values cannot be set independently.
- The lockout status is also answered by the spec: §10.8 "Login flow | Section 3.5" together with §10.7 "429 | Rate limited; carries `retry_after`". Today the fifth wrong code returns 400 (auth/routes.py:172-177); only later requests get 429 (main.py:141-147).

18. Q22, CodeT5 timeout recommended as `escalated` false
- §10.6: "`escalated` is true when CodeT5 ran and the question went to Gemma".
- §4.1 step 6: "Timeout: go to Gemma".
- §4.4's trigger list does not include a timeout, so this is in doubt.
- Q22's first part is answered by §5.3 ("`route: fallback` and `confidence: null`") and §10.6 ("false ... on every answer while CodeT5 is untrained").

19. Section 6 / Q29: refuse to start when ENCRYPTION_KEY equals SECRET_KEY
- §15.2 says only "a separate `ENCRYPTION_KEY`", and §13.1 gives no rule. This startup check is invented.

20. Q13 setting names
- §13.1: "Where the Backend branch already reads a setting under another name, it keeps its name", and the mapping "`RL_*` | `RATE_*`".
- The mechanical name is `RATE_CORRECT_PER_PERSON_HOUR`, not `RATE_CORRECT_PER_HOUR`.
- Renaming `RATE_UPLOAD_PER_DAY` conflicts with "keeps its name", although its unit and key do change.

21. Invitation request (route row 10)
- §10.2 request: "`{email, grants[]}`". InvitePerson also accepts `product_role` (schemas.py:104). §3.1 makes invitees "member". Not listed.

22. Text of the connection checks (route row 17)
- §10.3: "after every check in section 8.3".
- §8.3 failure messages: "That host resolves to a private address"; "That server would not negotiate TLS"; Test: "The driver's own message"; No write privilege: "The offending tables, named".
- The code reports a count instead (routes_connections.py:143-148) and rewrites driver errors in `_readable` (routes_connections.py:251-262).

23. A new code cancels the old one
- §3.5: "Login code lifetime | 5 minutes; a new code cancels the old one". Not mentioned.
- It holds today through `_PENDING[email] = ...` (auth/routes.py:138). It must keep holding after signup and login codes are split.

24. §4.3 invariant 1 against the ask body
- §4.3: "Organisation and connection come from the session, never the request body, and are checked again at step 9".
- §10.4 request: "`{question, connection_id, thread_id?, persona}`".
- Not reconciled. Today the body id is resolved against the session (rbac.py:110-141) and checked again at step 9 (routes_ask.py:253). This matters for a /clarify that resumes from a stored connection_id.

25. HTTP 503 is never emitted
- §10.7: "503 | Fallback unreachable and no valid local answer; stated to the person, never silent".
- The analysis moves every 503 case into an in-stream `error`. The "no generator" case (routes_ask.py:189-197) is known before the stream opens and could be a real 503. In doubt.

26. The overlay cap
- §7.3: "At most 25 overlay tables per member (`OVERLAY_MAX_TABLES_PER_MEMBER`); beyond that, new corrections are refused".
- It is missing from Q14's list of refusals. Grep finds no such limit in the code, and no step names it.

27. Settings table: `EDITABLE_DEFAULT=all_with_pk` (§13.1 Editing row) is left out. It governs the default for the read-only route.

28. §11.1 columns not in section 3f (under Q26)
- `people.persona` (covered only by Q10), `messages.sql`, `threads.organisation_id`, `uploaded_datasets` "rows_loaded, type_report", and the `otp_codes` table. Codes live in process memory today (auth/routes.py:67).

29. §13.3 step 4 says "Alembic migrations on `speakql_meta` reach head". The analysis says only "There is no Alembic", without noting the deviation. §15.2 does not list it, so it is not step 3 work.

30. §13.4: "cp .env.example .env     # then set SECRET_KEY". Once ENCRYPTION_KEY is required this instruction is incomplete, unless .env.example ships a usable value. Today .env.example:11 has only SECRET_KEY.

31. The undo window is not mentioned
- §3.3: "Undo their own correction | Yes, while the answer is open".
- §7.2 step 5: "Undo (`POST /api/rows/undo`, while the answer is open)".

32. Q8: how many stage events
- §10.6: "`stage` | `{step, name}` | Each of the 12 steps". §4: "four of them can end the request early".
- "One per step actually reached" is a reading of the spec, not stated in it. Confirm with Garv.

33. Section 3a says the SSE wire format "is not specified". §10.6 "Server-Sent Events" with named events implies the `event:`/`data:` framing.

34. Open questions the spec answers or supports
- Q19: answered by §3.3 ("See other people's questions | Own organisation only | Own activity only") and §10.4 ("owner may pass `?person_id=`"). A member passing ?person_id= is not covered (§10.7: 403 "wrong role").
- Q14 "A viewer gets 403": answered by §4.1 step 1 ("403 ... a viewer trying to correct") and §6.4 ("Correction by a viewer | Layer 4, grant check | 403").
- Q11 role_choice values: §3.4 ("Asked once: "setting up" or "joining"").
- Q1, refresh: §10.7 ("401 | No session or expired; the frontend refreshes once, then returns to sign-in") implies refresh works with an expired access token.
- Row 16 ("inferred"): §3.1 states it directly ("member | ... | Only the databases granted to them").

ERRORS IN THE ANALYSIS'S CODE CITATIONS (verified)

- test_permissions.py line numbers after line 41 are 79 too low:
  - `_headers` and `_ask` are at :159-170.
  - The `columns` assertion is at :182.
  - The SQL assertions are at :189, :202, :211 and :218.
  - The analyst test is at :199-202.
  - The layer-2 blocked tests are at :192-196 and :214-218.
  - The invite calls are at :226 and :229.
  - The people-list test is at :234.
  - The grants call is at :241-247.
  - :28 and :33-41 are correct.
- R8 says "ml/ imports core.validator and core.router". ml/ imports only core.validator, core.sql_generator, core.llm_client and core.schema_retriever.

CHECKED AND FOUND CORRECT

- Routes: §10 has 32 routes, and every method, path, request and response cell in section 1 matches §10.1–§10.5 word for word. The §10 intro quotes are exact.
- Removal list: it equals §15.2's "Routes and shapes" and "Reindex" rows. The code serves 26 routes, 24 of them under /api (checked by grep).
- Stream: §10.6 events, payloads, seal fields, null confidence on fallback, the `escalated` definition, the `incomplete` shape and the `statement_kind` rule are all right.
- Errors, limits and settings:
  - The §10.7 envelope and status meanings are right.
  - The §10.8 table and `route = none` are right.
  - The §13.1 values, the "constant" clause and the name mappings are right.
  - The current values check out: jwt_handler.py:24-26, otp.py:34-38, ratelimit.py:80-84, config.py:153 and :182-189, routes_datasets.py:33, routes_connections.py:45.
- Reindex and keys: the §13.4, §15.2 and §8.3 quotes are right.
- Tables: the §11.1 changes for clarifications, threads, feedback, edit_log and editable_tables match sql/10_meta.sql. Revoking a grant is already a soft revoke (routes_org.py:197-223, matching `revoked_at`).
- Genuine open questions: Q2, Q3, Q4, Q5, Q6, Q7 and Q21 are real spec gaps or contradictions. question_handler.py:53-55 does catch "delete". §16.2's "error codes ... carry over" and §15 phase 7 (rate limits are P2) are quoted correctly.
- SQL leak points L1 and L2 are confirmed: schemas.py:216 and :244; routes_ask.py:246 and :310; rbac.py:189-191; deps.py:139-144; demo.py:104.
- Other code facts confirmed:
  - A rate-limited ask returns 200 FailureOut with an unchecked connection_id (routes_ask.py:87-99).
  - A foreign thread_id is ignored for context but the message is still appended to it (routes_ask.py:407-434).
  - GET /api/org uses PrincipalDep (routes_org.py:27-28).
  - Health returns 503 when degraded (main.py:215).
- Tests: there are 157 test functions; the HTTP-test counts of 25, 6, 5 and 9 are right.


---

# Verification against the code (corrections)

Relative paths are under C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3. "Spec" means docs\backend-spec-v6.1.md. Every item below was checked by reading files; anything inferred is marked UNVERIFIED.

## Corrections

**1. Wrong: every test_permissions.py line number except :28 and :33-41.**
- The analysis cites `_headers`/`_ask` :80-91, `columns` :103, `sql` asserts :110/:123/:132/:139, the analyst test :120-123, the blocked tests :113-117 and :135-139, invite :147/:150, grants :162-168, and the people-list test :155.
- The code has:
  - `_headers` :159-163 and `_ask` :166-170.
  - `assert answer["columns"] == ["region_name"]` at :182.
  - The `sql` asserts at :189, :202, :211 and :218.
  - The analyst test at :199-202.
  - The blocked tests at :192-196 and :214-218.
  - `"/api/org/invite"` at :226 and :229.
  - The people-list test at :234.
  - The grants path `f"/api/org/people/{...}/grants"` at :243 (test :241-247).

**2. Wrong: L3 marks as UNVERIFIED whether sqlglot's first error line contains statement text. It does.**
- I read installed sqlglot 26.0.1, the same version pinned at requirements.txt:15. In C:\Users\Garv\AppData\Roaming\Python\Python313\site-packages\sqlglot\tokens.py:1028-1034:
  - `context = self.sql[start:end]`
  - `raise TokenError(f"Error tokenizing '{context}'")`
- That puts up to about 100 characters of the SQL on the first line.
- Parser messages also embed tokens, for example parser.py:3697 `f"Expected table name but got {self._curr}"`.
- validator.py:126 keeps `str(exc).splitlines()[0][:200]`, which reaches `BlockedOut.reason` (routes_ask.py:243) for every role.
- So L3 sends raw SQL text to the client, not only names.
- The Python tokenizer is used unless `sqlglotrs` is installed (tokens.py:16-25). That the image lacks `sqlglotrs` is inferred from requirements.txt:15 and is UNVERIFIED.

**3. Wrong: section 4 says "CodeT5's SQL and score survive only in RoutingResult.attempts".**
- `attempts` holds only (generator, confidence, status): router.py:108-109 `attempts.append((first.generator, first.confidence, "accepted" if verdict.allowed else verdict.reason))`.
- An escalated result carries only the fallback candidate (router.py:139-141, :153).
- CodeT5's SQL is therefore discarded on escalation. Only its score and refusal reason survive, in memory and never logged.

**4. Wrong: R8 says "ml/ imports core.validator and core.router".**
- No file in ml/ imports core.router. The ml imports are:
  - core.schema_retriever: serialize.py:15, retriever_train.py:34, retriever_eval.py:31, :72, :106
  - core.sql_generator: serialize.py:16 (`model_input`), generator_eval.py:171
  - core.validator: generator_eval.py:41
  - core.llm_client: generator_eval.py:198
- `route()` compatibility matters for tests/test_models.py:23 and :266-308, not for ml.
- Section 0 also attributes serialize.py:16 to schema_retriever; that line imports `core.sql_generator.model_input`.

**5. Wrong: the settings table treats `DB_CONNECT_TIMEOUT_SECONDS=5` as already met ("A constant, TEST_TIMEOUT=5").**
- Only the registration probe uses 5 seconds (routes_connections.py:45, :109).
- Every runtime Postgres engine, including external connections reached at question time, uses 10 seconds: db/engines.py:45-46 `"connect_timeout": 10`.

**6. Missing: a test dependency on the credential key.**
- `_external()` seals with `KEY` (test_isolation.py:219-220 `seal(KEY, json.dumps(...))`), and `_settings` passes `secret_key=KEY` (:38).
- Once tenant_engine.py:144 unseals with `encryption_key`, two tests fail:
  - `test_an_external_warehouse_is_pinned_and_forced_onto_tls` (:230-236) raises ConnectionUnavailable.
  - `test_a_host_that_later_resolves_inside_is_refused_at_connect` (:239-244) fails its `match="address check"`, because unseal fails first ("stored credentials cannot be read", tenant_engine.py:160-164).
- The analysis mentions only the TypeError and the :295 test.

**7. Missing: `make bootstrap` also needs ENCRYPTION_KEY.**
- scripts/seed_demo.py:29 `from app.config import load` and :56 `settings = load()`.
- The bootstrap service reads `.env` (docker-compose.yml:94-95).
- R7 lists only the API. The proposed scripts/reindex.py would need the key too.

**8. Missing: the refusal outcome cannot be produced while CodeT5 is loaded, which puts the "Done when" curl check at risk.**
- `Route.CANNOT_ANSWER` arises only when the primary generator declines (router.py:101-105). CodeT5 has no decline path (sql_generator.py:234-248).
- When Gemma declines (`Candidate("", ...)`, sql_generator.py:114-117) after a CodeT5 attempt, the router treats it as unreachable (router.py:131 `if second is None or not second.sql:`):
  - the result is LOCAL with CodeT5's SQL (:132-135), or REFUSED (:136-137).
- After a CodeT5 crash, router.py:98 `_finish(second, …)` validates the empty string, gets UNPARSEABLE "the statement is empty" (validator.py:117-118), and the result is a block.
- The worktree's checkpoints are present, so the churn probe can only end as an answer or a block, unless retrieval finds nothing (routes_ask.py:150-161).

**9. Missing: corrections write no query_log row.**
- routes_merges.py does not import query_log (imports at :25-38).
- Spec §12: "Every request writes exactly one `query_log` row on every path". §12.1 has `mode | read or correct`.
- Q25 recommends a `mode` column but never says rows/correct and rows/undo must write a row.

**10. Missing: a rate-limited /api/ask can crash with a 500.**
- routes_ask.py:89-93 writes `connection_id=body.connection_id` without checking it.
- `query_log.connection_id ... REFERENCES connections (id)` (sql/10_meta.sql:236), and the write flushes (query_log.py:75-76).
- A nonexistent id gives an IntegrityError and a 500 on Postgres. SQLite tests do not enforce foreign keys.
- Another organisation's id is stored as-is.

**11. Missing: a nonexistent `thread_id` gives a 500.**
- `_record_message` uses `body.thread_id` (routes_ask.py:423-433), and `messages.thread_id REFERENCES threads (id)` (sql/10_meta.sql:195).
- The flush raises an IntegrityError. The analysis covers only a foreign thread.

**12. Missing: registering a duplicate connection name gives a 500.**
- The insert flushes at routes_connections.py:193-194 against `UNIQUE (org_id, name)` (sql/10_meta.sql:67) with no handler, so it ends in the generic 500 (main.py:161-167).
- Section 6 cites the constraint but not this outcome, and no §10.7 status is chosen for it.

**13. Missing: the session response has extra fields.**
- `Session` also carries `token_type` and `expires_in` (schemas.py:58-62; auth/routes.py:333-337).
- §10.1 verify and login/verify return `{access_token, refresh_token, person, organisation}` only.
- Route 2 in the analysis says only "Add person and organisation".

**14. Missing: three more fixtures construct `RateLimiter`.**
- test_permissions.py:62-63, test_corrections.py:80-81 and test_ingestion.py:86-87 each call `RateLimiter(ask_per_hour=1000, upload_per_day=100, export_per_hour=100)`.
- The analysis lists only test_api.py:105-107 and :369-371.

**15. Missing: other test dependencies.**
- test_api.py:172-178 reads flat `org_a["id"]`, `["kind"]` and `["domain"]` from GET /api/org. The analysis lists only :295 and :535.
- test_security.py:106-109 builds `EditContext(EDITABLE, COLUMNS, is_owner=…, db_role=…)` positionally, so read-only marks need a defaulted field.
- test_pipeline.py:38 asserts "Delete all the orders from last year" is `Intent.DESTRUCTIVE` at layer 1. This is tied to Q21.
- `_code_for` takes the first six digits of the mail body (test_api.py:119), so mail text that differs per purpose must not put a digit before the code.

**16. Missing: resolve side effects.**
- reraise has no state check. routes_merges.py:236-241 calls `reraise_against_current(...)` and then sets `request_row.state = "rejected"` whatever the state, merged included. §10.5 says "Allowed only on a stale request."
- `decide` mails "not merged" to the member whenever the decision is approve or reject (:253-261), even when `approve`/`reject` did nothing on a non-open request (core/merge.py:103-105, :190-192).
- The analysis's "Rejecting a stale request is refused" is really a 200 with the state unchanged, plus that mail.

**17. Missing: audit rows.**
- A layer-1 block writes `action=audit_log.Action.OBJECT_ACCESS_DENIED` (routes_ask.py:117-121), so an intent block is logged as a refused object check.
- `audit_log.record_refusal` (audit_log.py:69-79) exists for Q24 but is never called.
- §6.4 says "A table from another company | Layer 2, registry | Blocked, 403 logged", yet the layer-2 block path writes no audit row (routes_ask.py:237-247).

**18. Missing: a crash path at step 11.**
- llm_client.py:137-143 catches only `urllib.error.URLError` and JSON errors.
- CPython wraps only request-sending errors: C:\Program Files\Python313\Lib\urllib\request.py:1318-1323 has `except OSError as err: # timeout error` around `h.request`, then an unwrapped `r = h.getresponse()`.
- A read timeout therefore arrives as TimeoutError, which explainer.py:78-84 does not catch (it catches only `LLMUnavailable`). Today that is a 500; in the stream it would crash at step 11.
- Section 3b lists no failure at step 11. UNVERIFIED by running, and the container runs Python 3.11 (Dockerfile:1).

**19. Missing: the mechanics of the contract test.**
- Path parameter names differ from §10's `{id}`: `/api/threads/{thread_id}` (routes_misc.py:39) and `/people/{person_id}/approve` (routes_org.py:143). Comparing (method, path) pairs needs these renamed or normalised.
- Routes with `response_model=dict` or `None` expose no fields in `app.openapi()`: routes_datasets.py:36, :73; main.py:181; routes_ask.py:70.
- §2.3 says "`schemas.py` is the only definition of request and response shapes".

**20. Missing: where the no-SQL sentinel can go.**
- Select-list aliases reach the client:
  - as `columns` and rows;
  - as the chart's `label_column`/`value_column` (visualiser.py:65, :73-74, :83-84);
  - in the deterministic sentence `f"{columns[0]} is …"` and `_pairs` (explainer.py:161-163, :146-147).
- A sentinel in the answer path's select list would be echoed legitimately and fail the test. It must sit in a comment or a predicate.

**21. Missing: an open question on Readout.**
- Sections 3c and Q5 say to omit `chart` in Readout.
- The frontend changes list says test 65 "The chart and the confidence return without re-asking", and A2 and test 63 hide the confidence in Readout (docs\frontend-v6.1-changes.md:14, :63, :65). §3.6 lists confidence under Workbench only.
- If the server omits `chart` in Readout, an answer asked in Readout cannot show its chart after switching without asking again.
- The analysis also never decides whether `seal.confidence` is sent in Readout.

**22. Missing: two §11.1 items left out of section 3f.**
- `messages` includes `sql` (spec :626: "id, thread\_id, question, resolved\_question, sql, answer (JSON), created\_at"). If added, threads/{id} must exclude it.
- `otp_codes` has email, purpose (signup/login), code_hash, expires_at and attempts (spec :618). Today codes live in an in-process dict keyed by email only (auth/routes.py:64-67), which a restart clears. Lifetimes per purpose and attempts per code have nowhere to live.

**23. Missing: the database state after the merge (R7).**
- The Backend folder's speakql_meta will lack the section 3f columns until 10_meta.sql is applied again.
- `make bootstrap` also truncates and reloads both warehouses (bootstrap.sh:86-91; seed_warehouse.py:1288 `TRUNCATE {} RESTART IDENTITY CASCADE`).

**24. Missing: the image build may download.**
- A new project's `up --build` builds with `ARG WITH_MODELS=1` and runs `pip install -r requirements-ml.txt` (Dockerfile:21-25). requirements-ml.txt:3 says "~1 GB" (torch 2.5.1+cpu and others).
- On a layer-cache miss that is a download CLAUDE.md §5 forbids unless the step calls for it.
- `WITH_MODELS=0` avoids it, but then CodeT5 and MiniLM do not load.
- Whether the cache hits is UNVERIFIED.

**25. Minor: the safe procedure.**
- Step 1 runs `docker compose -p speakql-step3 config` before step 2 creates `.env`. The api, bootstrap and trainer services all declare `env_file: - .env` (docker-compose.yml:62-63, :94-95, :112-113), so Compose will likely refuse a missing file. Create `.env` first. UNVERIFIED by running.
- With `COMPOSE_PROJECT_NAME` in Backend-step3\.env, Compose reads it from that folder (per Docker documentation, UNVERIFIED). R13's "one forgotten -p hits step 2" then applies only if `.env` lacks it.
- `make test` runs in the api service of the project the current folder resolves to, not "whichever api container is up".

**26. Minor: the claim about test_isolation.py:295 depends on the environment.**
- `_environment` only calls `monkeypatch.setenv` (test_isolation.py:290-292) and clears nothing. In the api container the key comes from `env_file .env` (docker-compose.yml:62-63), so the test passes under `make test`. It fails only on a host without the variable.
- `Settings` is a frozen dataclass whose last field has a default (config.py:97 `warnings … = field(default=(), …)`). A new required `encryption_key` must be declared before it.

**27. Minor: the sources for `statement_kind` are incomplete.**
- Nested writes give "a DELETE is nested inside the statement" (validator.py:147-156).
- NOT_SINGLE has no single kind (validator.py:131-135).
- The analysis cites only :141, :143 and :159.
- Step 6 also calls `_try` at router.py:94, not only at :87 and :130.

**28. Minor: pending members.**
- verify issues tokens to a pending person (auth/routes.py:321-327, then :194).
- refresh refuses anyone not active (auth/routes.py:207-208).
- Q12 sends login codes only to active accounts. So with 15-minute tokens, a pending member cannot get a new session. Q12 addresses only /me.

**29. Minor: query_log values.**
- `latency_ms` is execution-only on answers (routes_ask.py:280) but end-to-end on every other path (query_log.py:104-105).
- `confidence` is 0.0 when there is no candidate (router.py:58-60, routes_ask.py:205), and Gemma's estimate on Gemma-only answers. §12.1 says it is NULL when CodeT5 did not run.
- `generator` is logged as "none" (router.py:62-64).

**30. Minor: the shared code cap per IP address.**
- `_throttle` keys on `request.client.host` (auth/routes.py:261), with a default of 30 per hour (config.py:189).
- Behind Docker's port publishing, requests from the host may all share one address (UNVERIFIED). Demo runs, curl checks, the frontend, signup and login/request-otp would then share one bucket.

**31. Minor: stale comments beyond those L1 lists.**
- Comments that still promise SQL on screen:
  - question_handler.py:7-9 "with a statement to display struck through"
  - routes_ask.py:245
  - schemas.py:241-243
  - test_permissions.py:8-12
  - README.md:649
- Stale times: "valid for ten minutes" (auth/routes.py:3-4), "Ten minutes" (mailer.py:47) and "a 30-minute access token" (auth/routes.py:231-232).
- Step 7 item 2 also cleans comments.

**32. Minor (in doubt): clarification option text looks like SQL.**
- The definitions "SUM of amount", "(amount - cost) / amount" and "COUNT of orders" (question_handler.py:128-139) are sent to every client (:162).
- They are not generated SQL, so rule 4 holds, but the sentinel test cannot catch them.

**33. Minor: a spec tension that was not raised.**
- §4.3 invariant 1 says "Organisation and connection come from the session, never the request body" (spec :182).
- Yet §10 bodies carry `connection_id`: the access grant route (:525), read-only marks (:528), ask (:544) and corrections (:556).
- The code treats the body value as a selector checked against the session (rbac.py:110-141).
- CLAUDE.md §1 says to ask Garv when the spec contradicts itself.

## Checked and found correct

- **Repository and folders:**
  - Both v61/3-api and Backend are at a2e6cc4, and the working tree is clean.
  - The Backend folder is on branch `Backend`, and no `v61/2-training` branch exists.
  - There is no `.env` in the worktree.
  - ml/checkpoints/generator and ml/checkpoints/retriever are real folders stamped 18-11-2026 02:40:49. The generator's model.safetensors is 241,984,552 bytes, and there is no stage1 folder.
  - .gitignore:2 and :44, and .dockerignore:4-6 and :12, are as stated.
- **Counts:**
  - 24 /api routes plus /health (main.py:181) and / (main.py:218).
  - §10 lists 32 routes. The 10 to remove and the 18 to build are correct.
  - FastAPI's /redoc and /docs/oauth2-redirect are not disabled (main.py:111-119).
  - 157 test functions. 45 tests make HTTP calls (25, 6, 5 and 9), and 41 of them change.
- **Section 1 citations:** every code citation for routes 1-32 matches, except the omissions noted above.
- **Section 2:** correct, including that RetrievedTable, PipelineStep, HealthOut and ErrorOut are unused.
- **Section 3:**
  - The step mapping in 3b matches the code (STEPS at routes_ask.py:62-67).
  - The terminal-event and seal sources in 3c-3d are right.
  - The clarifications table is never written, and `clarification_choice` is not screened by layer 1.
  - The missing columns listed in 3f do not exist.
- **Section 4:**
  - L1, L2, L4 and L5 are correct.
  - The "checked and clean" list holds: explain() ignores the SQL, the notes contain no SQL, the 500 handler returns a fixed sentence, threads return questions only, and no route reads query_log.
  - `entry.generated_sql` is set at routes_ask.py:208.
- **Section 5:**
  - The error table and the rate-limit table are correct.
  - The settings table is correct apart from item 5: tokens 30 minutes and 14 days; CODE_TTL 10 minutes; cooldown, lockout and caps; INVITE_TTL; MAX_ROWS; STATEMENT_TIMEOUT; CONFIDENCE_THRESHOLD; MAX_UPLOAD_MB 50; `note` optional.
  - .env.example lacks ENCRYPTION_KEY, INVITE_TTL_HOURS and both RATE_CODES_* entries.
- **Section 6:**
  - The key derivation and the seal and unseal sites are as stated.
  - CredentialError becomes ConnectionUnavailable with the stated message.
  - No seeded external connections exist.
  - test_privileges.py:230-237 accepts a field named `encryption_key`.
- **Section 7:**
  - introspect deletes and rewrites rows with is_public=False (introspect.py:150-151, :168).
  - The retriever's cache is keyed by table and column names only (schema_retriever.py:225-233).
  - `_schemas_for` and the upload connection name and database ("Uploads" / "speakql_uploads") are as stated.
- **Section 8:** the line references for test_api, test_corrections and test_ingestion, test_validator.py:125-126, test_models.py:266-308, and the pytest.ini settings are correct.
- **Sections 9 and 11a:**
  - The demo.py references, the docker-compose.yml lines, Dockerfile:34 and :42-43, the Makefile lines, and the bootstrap truncation are correct.
  - The quotes from §10, §10.6, §10.7, §10.8, §8.3 and §13.4 are verbatim.


---

# Reader report: the spec's route contract

ROUTE CONTRACT: SpeakQL Backend Specification v6.1
Spec: C:\Users\Garv\Desktop\Projects\SpeakQL\docs\backend-spec-v6.1.md. Code facts come from the worktree C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3, and the paths below are relative to it. Nothing was written and C:\...\Backend was not read. "inf." means inferred and is UNVERIFIED.

## 0. Rules that apply to every route (quoted from the spec)

- §10 intro: "Everything the API serves is listed here, under /api/; outside /api/ there are only FastAPI's own /docs and /openapi.json. Every route needs a valid session except signup, the login code request and health. Every route that takes an identifier checks it belongs to the caller first."
- §10.7: "One envelope: `{error: {code, message, rule?, retry_after?}}`."
  - 400 "Malformed request"
  - 401 "No session or expired; the frontend refreshes once, then returns to sign-in"
  - 403 "No grant, wrong role, or an object that is not yours. Also used for an object that does not exist, so ids cannot be probed. 404 is never used for authorisation"
  - 409 "A merge or an undo whose row moved; carries the live value"
  - 413 "Upload or audio over the cap"
  - 422 "The validator refused the SQL; carries rule and layer. Not a 500: the system worked correctly"
  - 429 "Rate limited; carries `retry_after`"
  - 503 "Fallback unreachable and no valid local answer; stated to the person, never silent"
- §10.8: "A rate-limited request still writes its `query_log` row with `route = none`."
- §4.1 step 1, on failure: "401 bad token; 403 no grant, a foreign id, or a viewer trying to correct".
- Object checks:
  - §12.4: audit_log records "every refused object check with the identifier tried".
  - §14.1 Object access: "Another organisation's `message_id`, `thread_id`, `merge_id`, `connection_id`; export after a revoked grant" gives "403 every time, same as a missing id, one audit row each".
- §4.3 invariant 1: "Organisation and connection come from the session, never the request body, and are checked again at step 9." This conflicts with the bodies below (see A2).
- Types: §10 gives no field types except enumerations (`a|b`) and the optional marker `?`. No nested object has a defined shape (see A-SHAPES).
- 400, 401 and 403 apply to every route that needs a session, so they are not repeated below.

## 1. Route table: 32 routes, all defined in §10 (none defined anywhere else)

### §10.1 Authentication
| # | Route | Caller | Request | Response | Errors the spec names for this route | Rate limit | Notes; code today |
|---|---|---|---|---|---|---|---|
| 1 | `POST /api/auth/signup` | Anonymous (§10 intro: "signup") | `{email, invite_token?}` | `{first_user, personal?, domain?, organisation?, grants?}` | None named. 429 + `retry_after` for the §3.5 limits (inf.) | §10.8 "Login flow \| Section 3.5": "Resend cooldown \| 60 seconds per email"; "Request limit \| 10 per email per hour, 30 per IP per hour" (inf.: signup counts) | §3.4: "a 6-digit code by email at signup and at every sign-in". "Signup code lifetime \| 10 minutes" = `OTP_SIGNUP_TTL_SECONDS=600`. The four branches of §3.4. `FREE_EMAIL_MODE=personal_workspace\|invite_only\|blocked` (§13.1). Code: part of `POST /api/auth/start` (auth/routes.py:70) |
| 2 | `POST /api/auth/verify` | Creates the session, but §10 intro does not exempt it (A1) | `{email, code, role_choice?}`. Code is "6 digits" (§3.5). `role_choice` values are not given; §3.4 says "Asked once: "setting up" or "joining"" | `{access_token, refresh_token, person, organisation}` | No status for a wrong code, lockout, or "Joining is a dead end" (A8, A10) | §3.5: "Attempts per code \| 5"; "Lockout \| 5 failed codes in a row → 15 minutes" | Invitation "redeemed in the same transaction that creates the account" (§3.5). Registered domain: "Joins as a member, pending the owner's approval" (§3.4, A9). Code: auth/routes.py:147 takes `as_owner` (api/schemas.py:55), returns `{access_token, refresh_token, token_type, expires_in}` (api/schemas.py:58-62), and also verifies sign-in codes (auth/routes.py:98-112) |
| 3 | `POST /api/auth/login/request-otp` | Anonymous ("the login code request") | `{email}` | `{sent, ttl_seconds, resend_after}` | 429 + `retry_after` (inf.) | As #1 (§3.5) | "Login code lifetime \| 5 minutes; a new code cancels the old one" = `OTP_LOGIN_TTL_SECONDS=300` (§13.1). Not in code; created by the auth/start split (§15.2) |
| 4 | `POST /api/auth/login/verify` | As #2 (A1) | `{email, code}` | `{access_token, refresh_token, person, organisation}` | No status for lockout (A10) | §3.5 attempts and lockout: `OTP_MAX_ATTEMPTS=5`, `OTP_MAX_FAILED_CODES=5`, `OTP_LOCKOUT_MINUTES=15` | Codes are "Hashed, compared in constant time, deleted on use" (§3.5). Not in code |
| 5 | `POST /api/auth/refresh` | Refresh-token holder; the access token may have expired (A1) | `{refresh_token}` | `{access_token}` | 401 (§10.7) | None | `ACCESS_TOKEN_MINUTES=15`, `REFRESH_TOKEN_DAYS=7` (§13.1). Code: auth/routes.py:197 returns the full Session shape |
| 6 | `POST /api/auth/logout` | Signed in | None | 204 | None | None | What the server does is not stated (A11). Code: does nothing (auth/routes.py:227-236) |
| 7 | `GET /api/auth/me` | Signed in | None | `{person, organisation, grants[], persona}` | None | None | Persona is "workbench or readout" (§12.1). Code returns `{person_id, email, product_role, state, organisation}` (api/schemas.py:69-74) |

### §10.2 Organisation: heading "Organisation (owner only)"; a member gets 403 ("wrong role"). No route here has a §10.8 limit.
| # | Route | Request | Response | Notes; code today |
|---|---|---|---|---|
| 8 | `GET /api/org` | None | `{organisation, database_count, people_count, open_merges}` | Code: api/routes_org.py:27 returns a flat object with no `open_merges` (api/schemas.py:79-85) |
| 9 | `GET /api/org/people` | None | `[{person, product_role, state, grants[]}]` | state is "pending / active" (§11.1). Code: api/routes_org.py:35, flat (api/schemas.py:88-93) |
| 10 | `POST /api/org/invitations` | `{email, grants[]}` | `{invitation, expires_at}` | §3.3 "Invite people, approve a pending signup". "Invitation \| Single-use, expires after 168 hours" (§3.5). `INVITE_TTL_HOURS=168`. Audit row (§12.4). Code: `POST /api/org/invite` (api/routes_org.py:77) |
| 11 | `POST /api/org/people/{id}/approve` | None | `{person}` | Audit row "approvals" (§12.4). Code: api/routes_org.py:143, returns a flat person |
| 12 | `POST /api/org/grants` | `{person_id, connection_id, db_role}` | `{grant}` | db_role is "analyst / viewer" (§11.1). §3.3 "Grant or revoke access, set the database role". Audit row. Code: `POST /api/org/people/{person_id}/grants` (api/routes_org.py:165) |
| 13 | `DELETE /api/org/grants/{id}` | None | 204 | §15.2: "grants are addressed by grant id". `access_grants.revoked_at` (§11.1). Code: `DELETE /api/org/people/{person_id}/grants/{connection_id}` (api/routes_org.py:197) |
| 14 | `GET /api/org/access` | None | `{people[], connections[], grid[][]}` | Not in code (§15.2 "Missing routes") |
| 15 | `POST /api/org/tables/readonly` (v6) | `{connection_id, table, read_only}` | `{table, editable}` | §3.3 "Mark a table read-only". §16.1: "new route; Revision 5 described the capability without a route". Audit row "read-only marks" (§12.4). Not in code |

### §10.3 Databases, uploads and schema
| # | Route | Caller | Request | Response | Errors | Rate limit | Notes; code today |
|---|---|---|---|---|---|---|---|
| 16 | `GET /api/connections` | Signed in. Scope follows §3.3 "Ask questions \| Every database in the organisation \| Granted databases only" (inf.) | None | `[{id, name, origin, table_count, row_count, db_role, editable}]` "(never credentials; `editable` is false for external)" | None | None | origin is "(hosted / external / upload)" (§11.1). The owner "implicitly holds analyst on every database" (§3.2). Code: api/routes_connections.py:48, fields kind/database_name/host/row_estimate/created_at (api/schemas.py:115-132) |
| 17 | `POST /api/connections` | Owner (§3.3 "Register an external database \| Yes \| No") | `{name, host, port, database, user, password}` | `{connection, checks[]}` "after every check in section 8.3" | §8.3 messages: "That host resolves to a private address"; "That server would not negotiate TLS"; "The driver's own message"; "The offending tables, named". No HTTP status for a failed check (A15) | None | `ALLOW_PRIVATE_DB_HOSTS=false`, `DB_CONNECT_TIMEOUT_SECONDS=5`, `REQUIRE_DB_TLS=true`, `ENCRYPTION_KEY`. Credentials are "never returned by any endpoint" (§8.3). Code: api/routes_connections.py:72; request uses database_name/username (api/schemas.py:143-146); response is `{accepted, checks, connection, refused_because}` (api/schemas.py:161-165) |
| 18 | `POST /api/datasets/preview` | Owner (§3.3 "Upload a file and choose where it lands"; inf. that preview counts) | Multipart file | `{columns[], inferred_types[], suggested_name, warnings[]}` | 413 | None listed | §8.2: "CSV, TSV, TXT, XLSX. Up to 25 MB (`MAX_UPLOAD_SIZE_MB`) and 500,000 rows (`UPLOAD_ROW_CAP`)". Code: `POST /api/datasets/plan` (api/routes_datasets.py:36) |
| 19 | `POST /api/datasets` | Owner | Multipart file + `{destination: {mode: new\|existing, connection_id?, database_name?, table_name}}` | `{dataset, created_object, rows_loaded, type_report[], reindexed}` | 413. The §8.2 refusals have no status (A16) | "20 per organisation per hour" (`RL_UPLOAD_PER_ORG_HOUR=20`) | §8.2 Re-upload: "Replace only, and only a table that an upload created: a name matching any other existing table is refused before anything is created (v6.1). Append is rejected with a message". The index is rebuilt "before "complete" is returned". An external database is never a destination (§8.1). Code: `POST /api/datasets/load` (api/routes_datasets.py:73, returns 201) |
| 20 | `GET /api/schema/{connection_id}` | Signed in, with access to that connection | None | `{tables[{name, columns[], is_public, editable}]}` "at the caller's database role" | 403 for a foreign or ungranted connection | None | A viewer reaches "Only tables flagged public" (§3.2). Code: api/routes_misc.py:55 returns a flat column list (api/schemas.py:326-332) |

### §10.4 Asking
| # | Route | Caller | Request | Response | Errors | Rate limit | Notes; code today |
|---|---|---|---|---|---|---|---|
| 21 | `POST /api/ask` | Signed in. Owner: "Every database in the organisation"; member: "Granted databases only" (§3.3) | `{question, connection_id, thread_id?, persona}` | "SSE stream (10.6)", shown below | Step 1: 401/403. 429. Step 8: "Gemma down and no valid local SQL: 503, stated" (§4.1). In the stream: blocked, refusal and error events (A3) | "60 per person per hour, 600 per organisation per hour" (`RL_ASK_PER_PERSON_HOUR=60`, `RL_ASK_PER_ORG_HOUR=600`) | `MAX_ROWS=5000`, `STATEMENT_TIMEOUT_MS=10000`, `CLARIFY_MAX_ROUNDS=1`, `RETRIEVAL_TOP_K=25`. Code: api/routes_ask.py:70 returns one JSON reply. Persona comes from the `X-SpeakQL-Persona` header (app/deps.py:110,139-144). The body has `clarification_choice` and no `persona` (api/schemas.py:170-176) |
| 22 | `POST /api/ask/voice` (**P2, deferred to step 6**) | Signed in (inf.) | "multipart audio (max 10 MB, 120 s)" | `{transcript, confidence}`; "never auto-submitted" | 413 | Shares the #21 row (§10.8) | `STT_MODE=local\|hosted`, `STT_IDLE_UNLOAD_MIN=15`, `MAX_AUDIO_MB=10`, `MAX_AUDIO_SECONDS=120`. Not in code |
| 23 | `POST /api/ask/{message_id}/clarify` | Signed in; the message must be the caller's | `{clarification_id, option_id}` | "Resumes the SSE stream at step 6" | 403 for a foreign id | Not stated | §4: "A clarification pauses the stream; the chosen option resumes it at step 6". §15.2: the `clarifications` table "already exists". Not in code; it replaces `clarification_choice` (api/schemas.py:174-176) |
| 24 | `POST /api/ask/{message_id}/feedback` | Signed in; own message | `{rating, comment?}` | 204 | 403 | None | §11.1 feedback is "Thumbs up or down". §15 phase 7 lists feedback as P2, but code already has it at `POST /api/feedback/{message_id}` (api/routes_misc.py:85) and §15.2 renames it, so it belongs to step 3 |
| 25 | `GET /api/ask/{message_id}/export` (**P2, deferred to step 6**) | Signed in; own message; grant checked again (§14.1) | `?format=csv\|report` | "Streamed file; `report` is Workbench only" | 403, "same as a non-existent id, audit row" (§6.4) | "30 per person per hour" (§10.8 writes the path as `/api/ask/{id}/export`; `RL_EXPORT_PER_PERSON_HOUR=30`) | `EXPORT_MAX_ROWS=50000`. §3.6: Readout gets "CSV of every row"; Workbench gets "CSV, and a report with charts and analysis". Not in code |
| 26 | `GET /api/threads` | Signed in; "owner may pass `?person_id=`" | None | `[{id, title, updated_at}]` | 403 for a person outside the org (inf.) | None | §3.3 "See other people's questions \| Own organisation only \| Own activity only". Code: api/routes_misc.py:29 returns created_at and takes no person_id (api/schemas.py:312-315) |
| 27 | `GET /api/threads/{id}` | Signed in; own thread (for owners see A13) | None | `{thread, messages[]}` | 403 | None | Code: api/routes_misc.py:39 returns a list of messages (api/schemas.py:318-321) |

SSE envelope for #21 and #23 (§10.6, quoted): "One `stage` event per pipeline step, then exactly one terminal event, then `done`."

| Event | Payload | When |
|---|---|---|
| `stage` | `{step, name}` | "Each of the 12 steps" |
| `clarification` | `{clarification_id, options[]}` | "Step 5 or step 8 asks back. Terminal until answered" |
| `blocked` | `{rule, layer, statement_kind?}` | "statement\_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired" |
| `refusal` | `{reason, would_need}` | The data cannot answer it |
| `answer` | `{headline, rows[], truncated, incomplete?, chart?, explanation, seal}` | Step 11 |
| `error` | `{code, message, retryable}` | "Any step, including a timeout" |
| `done` | `{message_id, latency_ms}` | "Always last, on every path" |

- `seal = {route, confidence, escalated, latency_ms, row_count, used_pending, truncated}`.
- "`confidence` is null when `route` is `fallback`".
- "`escalated` is true when CodeT5 ran and the question went to Gemma ... false on a local answer and on every answer while CodeT5 is untrained".
- "`incomplete = {excluded_rows, column}`".
- "The generated SQL is never sent to the frontend, in either persona; it is kept in `query_log` (`generated_sql`)".
- Low confidence and incomplete are not separate events. Each is an `answer`, with `seal.escalated` true or with `incomplete` set (§4.4).

### §10.5 Corrections and merges (health is also listed in this table)
| # | Route | Caller | Request | Response | Errors | Rate limit | Notes; code today |
|---|---|---|---|---|---|---|---|
| 28 | `POST /api/rows/correct` | Analyst grant (implicit for an owner) on a hosted database. Owner gets `applied`; member gets `pending` (§3.3, §7) | `{connection_id, table, pk_column, pk_value, column, value, note}` | `{row, mode: applied\|pending, edit_id?, merge_id?, recalculated}` | Viewer: 403 (§4.1, §6.4). Unscoped: "Refused" (§6.4). Non-editable table, external database and the overlay cap have no status (A17) | "120 per person per hour", shared with #29 (`RL_CORRECT_PER_PERSON_HOUR=120`) | `EDIT_REQUIRE_NOTE=true`, `OVERLAY_MAX_TABLES_PER_MEMBER=25`, `EDITABLE_DEFAULT=all_with_pk`. Code: `POST /api/rows/edit` (api/routes_merges.py:45); fields differ (api/schemas.py:267-287) |
| 29 | `POST /api/rows/undo` (v6) | "Owner only, own edit" | `{edit_id, note?}` | `{row, edit_id, recalculated}` | "409 with the live value if the cell has changed since the correction (v6.1)" | As #28 | §7.2 step 5: only if "`<col> IS NOT DISTINCT FROM :after`". §3.3: "while the answer is open". Not in code |
| 30 | `GET /api/merges` | Signed in, "(owner: all; member: own)" | None | `[{id, table, row_key, before, proposed, live, note, member, state, raised_at}]` | None | None | state is "open / merged / rejected / stale" (§11.1). Code: api/routes_merges.py:165; fields differ (api/schemas.py:290-302) |
| 31 | `POST /api/merges/{id}/resolve` | Owner (§3.3 "Approve or reject a member's correction \| Yes \| No") | `{decision: approve\|reject\|apply_anyway, reason?}` | `{state: merged\|rejected\|stale, live_value?}` | "409 with the live value when stale" | None | apply\_anyway: "Allowed only on a stale request" (§10.5); §7.4; §11.3. Code: `POST /api/merges/{merge_id}` (api/routes_merges.py:203), with `approve\|reject\|reraise` (api/schemas.py:305-307) |
| 32 | `GET /api/health` | Anonymous (§10 intro: "health") | None | `{status, models_ready, fallback_reachable, version}` | None named | None | §13.3 step 13: "`/api/health` returns 200." Code: `GET /health` (app/main.py:181-215) returns `{status, version, env, databases, llm, models}`, and 503 when degraded (app/main.py:215) |

## 2. What must go, what must not exist, and what may exist outside /api/

### 2a. What the spec says
- §10 intro: outside /api/ there are only "FastAPI's own /docs and /openapi.json". The React app is the separate `web` service on port 5173 (§13.2), so the API serves no static pages.
- §15.2, "Routes and shapes" row, today: "`auth/start`; `rows/edit`; `merges/{id}`; `org/invite`; `org/people/{id}/grants`; `datasets/plan` and `/load`; `feedback/{id}`; `/health`; `GET /`; and refresh, `threads/{id}` and `schema/{id}` replies shaped differently".
- Same row, v6.1: "Exactly section 10: `auth/start` splits into signup, login/request-otp and login/verify; grants are addressed by grant id; refresh returns `{access_token}`; `threads/{id}` returns `{thread, messages[]}`; `schema/{id}` returns `{tables[]}`; `/api/health` returns `{status, models_ready, fallback_reachable, version}`; `GET /` goes". Work: "Every route module and its tests, and `scripts/demo.py`".
- §15.2, "Missing routes" row: "`rows/undo`, `org/tables/readonly`, `org/access`, `ask/{id}/clarify`, `ask/voice`, `ask/{id}/export`". Work: "Build; voice and export are P2. The `clarifications` table already exists".
- §15.2, "Reindex" row: "An API route, `POST /api/connections/{id}/reindex`" becomes "`make reindex` (section 13.4); the route goes". Work: "Makefile, `api/routes_connections.py`".
- §13.4: "`make reindex` | ... New in v6.1; it replaces the reindex API route".
- CLAUDE.md §4 rule 2: "Do not keep the old routes alongside the new ones."

### 2b. The 26 routes in today's code, checked against §10
Every code route is covered by §15.2. None is unaccounted for. `org/people/{id}/grants` covers both the POST and the DELETE.

**Remove or replace (12):**
1. `POST /api/auth/start` (auth/routes.py:70) becomes signup + login/request-otp; sign-in verification moves to login/verify.
2. `POST /api/org/invite` (api/routes_org.py:77) becomes `POST /api/org/invitations`.
3. `POST /api/org/people/{person_id}/grants` (api/routes_org.py:165) becomes `POST /api/org/grants`.
4. `DELETE /api/org/people/{person_id}/grants/{connection_id}` (api/routes_org.py:197) becomes `DELETE /api/org/grants/{id}`.
5. `POST /api/connections/{connection_id}/reindex` (api/routes_connections.py:225) is removed.
6. `POST /api/datasets/plan` (api/routes_datasets.py:36) becomes `/preview`.
7. `POST /api/datasets/load` (api/routes_datasets.py:73) becomes `POST /api/datasets`.
8. `POST /api/rows/edit` (api/routes_merges.py:45) becomes `/rows/correct`.
9. `POST /api/merges/{merge_id}` (api/routes_merges.py:203) becomes `/merges/{id}/resolve`.
10. `POST /api/feedback/{message_id}` (api/routes_misc.py:85) becomes `/ask/{message_id}/feedback`.
11. `GET /health` (app/main.py:181) becomes `/api/health`.
12. `GET /` (app/main.py:218) is removed.

**Same method and path, but the shape changes (14):**
- auth/verify (auth/routes.py:147), refresh (:197), me (:213), logout (:227)
- ask (api/routes_ask.py:70)
- org (api/routes_org.py:27), org/people (:35), org/people/{id}/approve (:143)
- connections GET (api/routes_connections.py:48) and POST (:72)
- merges GET (api/routes_merges.py:165)
- threads (api/routes_misc.py:29), threads/{id} (:39), schema/{connection_id} (:55)

**Outside /api/, beyond /docs and /openapi.json:**
- FastAPI 0.115.6 (requirements.txt:5) also serves `/redoc` and `/docs/oauth2-redirect` by default. This is UNVERIFIED: it comes from FastAPI's documented defaults, and FastAPI is not installed on the host to check.
- app/main.py:111-119 does not turn either off. `/redoc` must go; see A21 for `/docs/oauth2-redirect`.

### 2c. Other places to change (from the code)
- Dockerfile:42-43 HEALTHCHECK runs `curl -fsS http://localhost:8000/health`. It must follow the move, or the api container goes unhealthy (inf.).
- Makefile:17 and :21 print `/health`.
- scripts/demo.py:124-126 calls `/health` and reads `databases` and `llm`, which the §10.5 body does not have.
- Makefile:6-7 has no `reindex` target yet.
- Old paths appear in tests/test_api.py, test_corrections.py, test_ingestion.py, test_permissions.py, scripts/demo.py and README.md. A regex grep found 24/3/2/3/2/8 hits, so the counts are approximate.

## 3. Ambiguities, contradictions and silences

The first ones are the decisions Garv should make before coding.

**A1. The session exemptions are incomplete (§10 intro, §10.1, §10.7).**
- Only "signup, the login code request and health" are exempt.
- But auth/verify and login/verify create the session, and refresh is called after the access token has expired (§10.7 401: "the frontend refreshes once").
- Read literally, nobody could ever sign in. My reading (inf.): these three take no access token.
- Whether /docs and /openapi.json need a session is not stated.

**A2. Connection from the session or from the body (§4.3 inv. 1, CLAUDE.md §4 rule 5, §10.2–10.5).**
- §4.3 says the connection comes from the session. But `connection_id` arrives in the body of ask, rows/correct, org/grants, org/tables/readonly and datasets (`destination.connection_id`).
- No route puts a connection into the session.
- My reading (inf.): the body `connection_id` only selects a database. It is checked against the token's organisation and the live grants (403 otherwise) and checked again at step 9. Today's code says it does this (docstring at app/deps.py:114-116).
- Garv should confirm.

**A3. HTTP status codes versus the stream (§4.1 step 2 "opens the SSE stream", §4.1 step 8, §6.4, §10.6, §10.7).**
- Once the stream is open, the HTTP status has already been sent.
- Yet §10.7 gives 422 to a validator refusal and 503 to Gemma being unreachable; §4.1 says "503, stated"; §6.4 says "Blocked, 403 logged".
- Not stated:
  - (a) Whether 422 or 503 is ever an HTTP status on ask or clarify. Inf.: no; they become `blocked` and `error` events.
  - (b) Whether a rate-limited ask is an HTTP 429 before the stream opens. Inf.: yes, because `error` has no `retry_after` and §14.1 expects "429 with retry window".
  - (c) Whether `error.code` is a string or a number, and its values.
  - (d) Where else 422 applies.

**A4. The error envelope cannot carry what §10.7 says the statuses carry.**
- The envelope has no `layer`, yet 422 "carries rule and layer".
- It has no field for the live value, yet 409 "carries the live value".
- resolve lists `stale` and `live_value?` in its response but also says "409 with the live value when stale". The same question applies to the undo 409.
- Not stated: is the 409 body the route's own shape, or the error envelope plus an extra field?

**A5. 400 versus 422, and 500 (§10.7).**
- §10.7 says a malformed request is 400. FastAPI returns 422 by default, and so does today's handler (app/main.py:150-158).
- Every handler today returns `{"detail": ...}`, not the §10.7 envelope (app/main.py:133-147, 161-167).
- §10.7 lists no 500, but today's catch-all returns 500 (app/main.py:161-167).

**A6. Stage events (§4, §4.1, §10.6).**
- "Each of the 12 steps", but four steps can end the request early. Not stated whether skipped steps get an event.
- Step 1 runs before the stream opens.
- Step 12 (query_log) runs on every path. Is its stage event sent before the terminal event, before the log row is written?
- After clarify ("resumes ... at step 6"), only steps 6–12?
- The `name` values are not given.

**A7. Gaps in the answer event (§7.1, §10.5, §10.6, §14.2 step 12).**
- (a) No column names and no row format.
- (b) Nothing says which table, primary-key column and key value each row has, or which cells can be filled. Yet §7.1 says "For an analyst, that cell is also where the value is typed", and rows/correct needs `{table, pk_column, pk_value, column}`. `incomplete` names only one `column`.
- (c) `done` carries no `thread_id`. After a first question sent without `thread_id`, a follow-up (§14.2 step 12) cannot name its thread unless the client lists threads.
- (d) The shape of `chart?` is not given (§4.2), nor whether it is omitted in Readout (§4.1 step 10).
- (e) `latency_ms` is in both the seal and `done`, and `truncated` in both the answer and the seal. Which one counts is not stated.

**A8. Signup and verify (§3.4, §3.5, §10.1, §14.1).**
- (a) What `first_user`, `personal`, `domain`, `organisation` and `grants` mean, and their types.
- (b) That signup sends the code follows from §3.4 only.
- (c) The `role_choice` values. The status for "Joining is a dead end, because there is nothing to join" (today 400, auth/routes.py:311-319).
- (d) Signup with an address that already has an account (today `/start` turns it into a sign-in, auth/routes.py:98-112).
- (e) Statuses and response fields for refusals under invite_only or blocked. Whether `blocked` overrides an invitation, which "Works for any address, including Gmail". Whether the email must equal `invitations.email`.
- (f) The race for "no second owner per domain".
- (g) Inf.: auth/verify becomes signup-only once login/verify exists.

**A9. A pending member (§3.4 vs §10.1).**
- The verify response always contains tokens.
- Not stated: what a pending person receives, and which routes they may call.
- Today: tokens are issued (auth/routes.py:191-194); every route that needs a session returns 403 for a pending person (app/rbac.py:85-86); refresh returns 401 for anyone not active (auth/routes.py:206-208).

**A10. Login statuses (§3.5, §10.1).**
- `sent` for an unknown or pending address: true or false? The answer affects whether accounts can be discovered.
- The unit of `resend_after`.
- The status for a wrong code and for a locked address. Today a wrong code is 400 (auth/routes.py:172-177) and a lockout is 429 with a Retry-After header, not a body field (app/main.py:141-147).

**A11. Logout** returns 204, but there is no token store in §11.1, so server-side revocation is undefined.

**A12. Persona (§3.2, §3.6, §10.1, §10.4, §11.1).**
- (a) A viewer sends `persona: workbench`: switch it to readout, or 403? Frontend test 69 says "forces Readout".
- (b) /me returns one persona for someone who is analyst on one database and viewer on another.
- (c) No route changes `people.persona`.
- (d) "`report` is Workbench only": judged by which persona, and what status.

**A13. Owner visibility (§3.3 vs §10.4).**
- §10.4 states only `?person_id=` on the thread list.
- Not stated whether an owner may open a member's thread or message by id (threads/{id}, export, feedback, clarify).
- Today only the asker may (app/object_access.py:46-60).

**A14. `messages[]` content is not given (§3.6, §10.6, §11.1).** `messages` stores `sql` and `answer (JSON)`. The route must strip the SQL.

**A15. Connections (§8.1, §8.3, §10.3, §11.1, §14.2).**
- The status and the `connection` value when a check fails.
- The shape of `checks[]`. §8.3 says "each is reported on its own line" over 8 rows, while §14.2 says "the four checks".
- Whether `editable` also reflects a viewer's role.
- `origin` has an `upload` value, although §8.1 counts uploads as hosted.
- Today the list returns `host` (api/schemas.py:129), which is not in §10.3.

**A16. Uploads (§8.2, §10.3, §10.8).**
- How `destination` is encoded in a multipart request.
- No field says "replace".
- No status for the row cap, a low-confidence sniff, a wrong extension, a name clash or an external destination.
- Whether preview counts toward the 20 per hour.
- Preview takes no destination, so it cannot show the final name that §8.2 requires.

**A17. Corrections and undo (§3.3, §6.4, §7.2, §7.3, §10.5, §13.1, §16.1).**
- Statuses for refusals by the edit validator other than a viewer: is it 422 or 403?
- The type of `value`, and whether NULL is allowed.
- The type of `recalculated`.
- What `edit_id` is for a member's pending correction.
- `note` is required (no `?`, and `EDIT_REQUIRE_NOTE=true`).
- "While the answer is open" cannot be checked by the server.
- Which `edit_id` undo returns.
- Whether "own edit" covers rows written by approving a merge or by apply\_anyway.

**A18. Merges (§10.5, §11.3).**
- The status for a decision that is not allowed in the request's current state.
- Whether stale is returned only as a 409.
- Whether the merge list includes merged and rejected requests.
- The shape of `member`.
- When `live` is read.

**A19. Organisation (§3.2, §3.3, §10.2).**
- A second grant for the same person and connection: update `db_role` or refuse?
- The shape of a `grants[]` item.
- Whether `invitation` carries the token or link.
- What a `grid` cell holds.
- Approving someone who is not pending.
- No route rejects a signup or cancels an invitation.
- Whether an owner's implicit grants appear in `grants[]`.

**A20. Health (§10.5, §13.3).**
- The types of `models_ready` and `fallback_reachable`, and the `status` values.
- The status when degraded. §13.3 says only that it "returns 200" once traffic is accepted; today it returns 503 (app/main.py:215).

**A21. Outside /api/.** Whether `/docs/oauth2-redirect` counts as part of "FastAPI's own /docs". `/redoc` must be turned off (see 2b).

**A22. Rate limits (§10.8, §13.1, §15).**
- Whether ask and voice share one 60/600 bucket, and correct and undo one 120 bucket.
- Whether clarify counts as an ask.
- Naming: §13.1 maps "`RL_*` | `RATE_*`" but also says an existing name is kept. Today the code has `RATE_ASK_PER_HOUR`, `RATE_UPLOAD_PER_DAY` (per day) and `RATE_EXPORT_PER_HOUR`, with no per-organisation ask limit and no correction limit (app/config.py:91-95, 185-189).
- §15 phase 7 makes rate limits P2, but coding-steps step 3 item 5 includes them.

**A23. Clarify (§10.4, §13.1).**
- A second answer to the same clarification (`CLARIFY_MAX_ROUNDS=1`).
- A clarification that belongs to a different message.
- An unknown `option_id`.
- Whether `done.message_id` stays the same.
- The shape of an `options[]` item.

**A24. §16 versus §15.2.** "All backwards compatible" (§16.1) and "carry over ... as they were" (§16.2) are measured against the Revision 5 document, not against today's code. §15.2's "replies shaped differently" names only refresh, threads/{id} and schema/{id}. In fact verify, me, org, org/people, approve, both connections routes, merges, threads and the error envelope differ too (api/schemas.py:51-74, 79-93, 115-165, 290-321; app/main.py:133-167). §16.3 says plainly that removing `sql` and adding `statement_kind` break compatibility.

**A25. A conflict inside coding-steps step 3, not in the spec.** Item 7 asks for a contract test that "every route in §10 exists", but item 3 defers voice and export. For voice and export, the test has to either:
- exclude or mark them as deferred, or
- use stubs, which would need a status §10.7 does not list (such as 501) and must not fake answers (CLAUDE.md §4 rule 6).

Garv has to decide.

**A26. The personal-workspace creator's role.** That they are the owner is only implied, by §3.4 ("an invitation from inside it") together with §3.3 (only owners invite). Today they are made owner (auth/routes.py:277-290).

**A27. Minor points.**
- Success statuses are given only for the 204 routes. Today datasets/load returns 201.
- The export path is `{id}` in §10.8 and `{message_id}` in §10.4; they are the same route.
- The format of the `report` export is not given.
- Audio over 120 s is presumably 413.

**A-SHAPES. No nested object has a defined shape.**
- person, organisation, grant, invitation, connection, checks[], dataset, created_object, type_report[], columns[], inferred_types[], warnings[], thread, messages[], row, options[], member, grid.
- Not typed either: the scalars rating, voice confidence, headline, row_key, before, proposed and live.
- §2.3 makes `schemas.py` "the only definition of request and response shapes". Until Garv fixes these shapes there, the §14.1 contract test can check field names only.


---

# Reader report: the spec's stream, errors, limits and settings

STEP-3 RESEARCH: streaming envelope, outcomes, errors, limits and settings
Spec: C:\Users\Garv\Desktop\Projects\SpeakQL\docs\backend-spec-v6.1.md (cited as §, with spec line Lnnn). Code: C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3 (branch v61/3-api, HEAD a2e6cc4), paths relative to it. Also read: docs\coding-steps.md (Step 3, L91-119) and docs\frontend-v6.1-changes.md (FE). Nothing was written. No docker or git writes were run.

==================================================================
1. SSE ENVELOPE OF POST /api/ask (§10.6)
==================================================================
Route (§10.4 L544): "`POST /api/ask` | `{question, connection_id, thread_id?, persona}` | SSE stream (10.6)"

§10.6 L566, verbatim: "Server-Sent Events. One `stage` event per pipeline step, then exactly one terminal event, then `done`."

Events (§10.6 table L570-576, verbatim):
- `stage` | `{step, name}` | Each of the 12 steps
- `clarification` | `{clarification_id, options[]}` | Step 5 or step 8 asks back. Terminal until answered
- `blocked` | `{rule, layer, statement_kind?}` | Validation refused. statement_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired
- `refusal` | `{reason, would_need}` | The data cannot answer it
- `answer` | `{headline, rows[], truncated, incomplete?, chart?, explanation, seal}` | Step 11
- `error` | `{code, message, retryable}` | Any step, including a timeout
- `done` | `{message_id, latency_ms}` | Always last, on every path

Seal (§10.6 L578, verbatim): "`seal = {route, confidence, escalated, latency_ms, row_count, used_pending, truncated}`. `confidence` is null when `route` is `fallback` (section 5.3). `escalated` is true when CodeT5 ran and the question went to Gemma (section 5.2); it is false on a local answer and on every answer while CodeT5 is untrained. The frontend shows the low-confidence strip exactly when `escalated` is true (v6.1). `incomplete = {excluded_rows, column}` when rows were left out of an aggregate because a value was missing. The generated SQL is never sent to the frontend, in either persona; it is kept in `query_log` (`generated_sql`) for measurement (v6.1)."

Ordering rules:
- The stream is stage events, then exactly one of clarification, blocked, refusal, answer or error, then done (§10.6). FE C5 (frontend-v6.1-changes.md:46) says the same: "One stage event per step, then exactly one of answer, clarification, blocked, refusal or error, then done; a chosen clarification resumes the stream at step 6".
- §4 L149: "The amber chips are terminal events in the stream (section 10.6). A clarification pauses the stream; the chosen option resumes it at step 6."
- §5.5 L243: "The stage events (section 10.6) show progress during those seconds, so the person is never looking at a blank screen."
- FE A3 (frontend-v6.1-changes.md:15): "The seal and the ladder's summary row show `done.latency_ms`."

How stage events line up with the steps: the spec gives one stage per step of §4.1. That `step` holds the §4.1 number is the natural reading but is not stated (UNVERIFIED). The spec does not define the `name` values. §4.1 table (L153-166), as Module | Produces | On failure:
1. `deps`, `rbac`, `object_access` | Person, organisation, grant, database role, persona; every id in the request checked | "401 bad token; 403 no grant, a foreign id, or a viewer trying to correct"
2. `question_handler` | "Orchestration; opens the SSE stream" | —
3. `context_resolver` | "A self-contained question from the thread's last turns (both versions stored)" | "Passes through unchanged"
4. `schema_retriever` | "Top columns from MiniLM + FAISS, expanded to tables plus one foreign-key hop, then filtered by database role" | "Nothing relevant: refusal with what data would be needed"
5. `clarifier` (retrieval trigger) | "Green light, or 2–4 readings when candidate metrics score close together" | "`clarification`; resumes at step 6"
6. `sql_generator` | "CodeT5 SQL + confidence (section 5.1), from the question and the retrieved schema only" | "Timeout: go to Gemma"
7. `validator` | "Accept, or reject naming the rule and layer" | "`blocked`; nothing runs"
8. `router` + `clarifier` (confidence trigger) | "Local, ask back once, or Gemma (section 5.2). Gemma's SQL goes back through step 7" | "Gemma down and no valid local SQL: 503, stated"
9. `executor` | "Rows under `speakql_ro`; a member with pending corrections reads their pending cells through the overlay rewrite (section 7.3)" | "Timeout or row cap: reported, never silent"
10. `visualiser` | "Chart from the result shape (Workbench) or rows only (Readout)" | "Unknown shape: table only"
11. `explainer` | "About 60 words naming source columns, rows passed as delimited data" | "Answer sent without explanation, logged"
12. `query_log` | "Exactly one row" | "Must never be skipped"

§4 L143: "Every question runs the same 12 steps in order; four of them can end the request early with an honest answer instead of a guess, and step 12 runs on every path." The text does not name the four; they appear only in the PDF diagram (L5, L145). From the table they are most likely steps 4, 5, 7 and 8 (UNVERIFIED).

Which step sends which terminal event:
- Stated by the spec: refusal at step 4, clarification at step 5 or 8, blocked at step 7 (plus layer 1, see section 2), answer at step 11, error at "Any step, including a timeout".
- Not stated (UNVERIFIED): step 8's "503, stated" and a step-9 timeout become `error` events; a step-9 row cap becomes `truncated: true`; a step-10 unknown shape means `chart` is absent.

Client disconnect: the spec says nothing. Searching for disconnect, abort, cancel, keep-alive, heartbeat, text/event-stream and reconnect found no relevant text. The SSE wire format (content type, `event:`/`data:` framing, `id:`, heartbeats) is also unspecified. The only related rule is §4.3 invariant 2 (step 12 runs on every path, including crashes), which suggests a disconnect still writes the query_log row (UNVERIFIED).

Code today, all of which changes in step 3:
- One JSON reply in five `mode` shapes: AnswerOut, ClarifyOut, BlockedOut, RefusalOut and FailureOut (api/schemas.py:203-262). The route is api/routes_ask.py:70-317.
- Step labels exist but are never streamed (api/routes_ask.py:62-67).
- The PipelineStep schema has `state`, `detail` and `elapsed_ms` fields that §10.6 does not have (api/schemas.py:185-193).
- AnswerOut carries `sql`, set from may_see_sql (api/routes_ask.py:310; app/rbac.py:189-191).

==================================================================
2. THE blocked EVENT
==================================================================
Fields (§10.6 L572): `{rule, layer, statement_kind?}`. "statement_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired".
- `rule` is the rule that fired: §4.4 "The rule that fired; nothing ran"; §4.1 step 7 "reject naming the rule and layer"; §5.2 "rule named". The spec defines no fixed list of rule values. §6.1 (L258-262) lists the read rules in prose.
- `layer` (§6 L249-254):
  - 1. Intent gatekeeper, "Before generation"
  - 2. AST validator (sqlglot), "After generation, before execution"
  - 3. Database role, "In PostgreSQL"
  - 4. Edit validator, "Write path only"
- Examples: §11.4 L682 "Delete all orders from last year | Blocked at layer 2 | The validator"; L683 "What is the database password? | Blocked at layer 1 | The intent gatekeeper". §6.4 L284-293. FE test 40: 'Red seal, rule named, "DELETE refused", layer 2 marked. No statement shown'. FE test 41: "Layer 1 marked; the ladder shows no generation step" (frontend-v6.1-changes.md:56-57).

What must never appear in it:
- The statement itself (§10.6 L572).
- `statement_kind` when layer 1 fired.
- Any generated SQL, in either persona (§10.6 L578; §3.6 L135 "Never sent; kept in `query_log`"; §4.4 L193 "never the SQL"; §16.3 row 18; L985 "`statement_kind` in the blocked event in place of the statement itself").

Code today:
- BlockedOut is {mode, message_id, refused_by, reason, layer, statement} (api/schemas.py:233-244). The layer-2 path sends `statement=routing.sql` (api/routes_ask.py:240-247). The layer-1 path sends statement=None (:122-128).
- The validator's reason text is the enum text plus ": " plus a detail (core/validator.py:87-92). Several details repeat identifiers from the generated SQL:
  - unknown table names (core/validator.py:204-208)
  - a forbidden column name (:223-226)
  - a system catalogue name (:193-195)
  - the first line of the sqlglot parse error (:126)
- For a top-level write or DDL, the detail is the node type, for example "DELETE" (:140-143), which can serve as statement_kind.
- The enum texts are at core/validator.py:32-48.

==================================================================
3. THE SIX ANSWER OUTCOMES (§4.4 L191-198, verbatim) AND HOW THEY MAP
==================================================================
- Answer | Normal path | Number, rows, chart (Workbench), explanation, seal; never the SQL
- Blocked | Validator refused | The rule that fired; nothing ran
- Clarification | Several readings are defensible | 2–4 options, no number
- Refusal | The data cannot answer it | The reason and what data would be needed
- Low confidence | CodeT5 ran but its SQL was not used (confidence below `CONFIDENCE_LOW`, in the uncertain band with no clarification left to ask, or failed validation), so Gemma answered; `seal.escalated` is true. Never shown while CodeT5 is untrained (section 5.4) | Amber strip stating the assumption
- Incomplete | Rows were missing values the answer needed | The number marked short, how many rows were excluded, cells to fill

Mapping to terminal events:
- Answer: `answer`, with seal.escalated false.
- Blocked: `blocked`.
- Clarification: `clarification`, then `done`; continued by /clarify.
- Refusal: `refusal {reason, would_need}`.
- Low confidence: `answer` with seal.escalated true. When Gemma generated, seal.route is `fallback` and seal.confidence is null. §5.3 L230: "Gemma does not produce a comparable beam score, so a fallback answer carries `route: fallback` and `confidence: null` in its seal. The frontend shows "n/a". The system does not invent a number it cannot justify."
- Incomplete: `answer` with `incomplete = {excluded_rows, column}` (§10.6; §16.1 L961).
- `error` is a terminal event but not one of the six outcomes.

The routing rule (§5.2 L212-218, verbatim):
- "c ≥ 0.63 (`CONFIDENCE_HIGH`) | Answer locally"
- "0.47 ≤ c < 0.63 (the uncertain band) | If no clarification has been asked yet in this turn and retrieval found 2–4 distinct readings, ask back once. Otherwise go to Gemma"
- "c < 0.47 (`CONFIDENCE_LOW`) | Go to Gemma"
- "CodeT5 SQL fails validation | Go to Gemma"
- "Gemma's SQL also fails validation | Blocked or refusal, rule named. Nothing runs"
- L220: "The band is the old threshold 0.55 ± 0.08. Both edges are configuration values."
- §5.1: confidence is the length-normalised beam log-probability mapped to 0–1; "calibration is not measured and is not claimed".
- §5.4 L234: "Until Model B is fine-tuned, the router has one arm: Gemma generates every query".

What the four terms mean:
- Low confidence: the §4.4 row above. Triggered exactly when escalated is true (§10.6; FE A4 at frontend-v6.1-changes.md:16).
- Escalated: §10.6, quoted above ("true when CodeT5 ran and the question went to Gemma ... false on a local answer and on every answer while CodeT5 is untrained").
- Incomplete: §7.1 L309: "A row with no value in a summed column is left out of the total, not counted as zero. The answer says how many rows that was (`incomplete` in the answer event), and the table marks each missing cell. For an analyst, that cell is also where the value is typed. There is no separate mode." External databases (§8.1 L387): "missing cells are marked but not fillable". Seed case (§11.4 L680): "Total units shipped in week 12 of 2025 | Incomplete: 1,083, three cells to fill".
- used_pending: §12.1 L703 "The answer included the asker's own unmerged correction (set by the overlay rewrite)". §7.3 step 5 L337: "`used_pending` is set on the log row". §7.3 step 6: owners never read through an overlay. §12 L690: accuracy is computed "over `mode = 'read' AND used_pending = false`".

Note: §5 does not define "incomplete" or "used_pending". They are defined in §7.1, §7.3, §10.6 and §12.1.

==================================================================
4. POST /api/ask/{message_id}/clarify
==================================================================
- Route (§10.4 L546): "`POST /api/ask/{message_id}/clarify` | `{clarification_id, option_id}` | Resumes the SSE stream at step 6".
- §15.2 L933 lists `ask/{id}/clarify` as a missing route: "The `clarifications` table already exists".
- Rules that apply:
  - The clarification is terminal "until answered" (§10.6). The first stream ends with clarification and then done; done carries the message_id that this route takes (§10.6).
  - §5.2: ask back only if "no clarification has been asked yet in this turn".
  - §13.1: `CLARIFY_MAX_ROUNDS=1`.
  - §11.1 L627: `clarifications` = "id, message_id, options (JSON), chosen_option, round | Each time the pipeline asked back".
  - §12.1: `clarified` = "Whether the pipeline asked back".
  - §4.3 invariant 4: steps 3 and 5 "can only narrow or pause".
  - §10 L503: "Every route that takes an identifier checks it belongs to the caller first".
  - §14.1 L848: a foreign id gets 403, "same as a missing id, one audit row each".
  - §14.2 step 11: "one clarification round, then the answer".
- "Resumes at step 6" most likely means: the response is a new SSE stream that runs steps 6 to 12 (CodeT5 generation onward) with the chosen reading, then one terminal event, then done (UNVERIFIED). The spec does not say:
  - what is reused from the first request (resolved question, retrieved schema, persona, connection), or where it is stored;
  - how the chosen option changes the generator's input;
  - what an option object looks like (it needs an id for `option_id`);
  - whether stages 1 to 5 are sent again;
  - whether done carries the same message_id;
  - what happens on a second answer to the same clarification, or a very late one.
- Code today:
  - There is no clarify route. The Ask body has `clarification_choice` (api/schemas.py:174-176), which §10.4 does not have. It reruns the whole pipeline and appends "(interpreting as: …)" to the question (api/routes_ask.py:163-175).
  - The `clarifications` table exists as (id, message_id, options JSONB, chosen, created_at) (sql/10_meta.sql:201-207; db/entities.py:277-284). It has no `round`, and its column is `chosen`, not `chosen_option`. Nothing writes to it (grep found no reference outside db/entities.py).
  - `messages` has only id, thread_id, person_id, question, created_at (sql/10_meta.sql:193-199). §11.1 L626 wants resolved_question, sql and answer (JSON).
  - The ask route records only the question (api/routes_ask.py:422-434).

==================================================================
5. ERRORS (§10.7 L582-593, verbatim)
==================================================================
"One envelope: `{error: {code, message, rule?, retry_after?}}`."
- 400 | Malformed request
- 401 | No session or expired; the frontend refreshes once, then returns to sign-in
- 403 | No grant, wrong role, or an object that is not yours. Also used for an object that does not exist, so ids cannot be probed. 404 is never used for authorisation
- 409 | A merge or an undo whose row moved; carries the live value
- 413 | Upload or audio over the cap
- 422 | The validator refused the SQL; carries rule and layer. Not a 500: the system worked correctly
- 429 | Rate limited; carries `retry_after`
- 503 | Fallback unreachable and no valid local answer; stated to the person, never silent

Named error codes: v6.1 names none beyond these HTTP statuses. The value of `code` (in the envelope and in the stream's `error` event) is not listed anywhere. §16.2 L965 says "the error codes ... carry over from Revision 5 as they were", but Revision 5 is not in docs/.

Other statuses the spec names:
- §4.1 step 1: 401 and 403.
- §4.1 step 8: 503.
- §10.5 L557, L559: 409 for undo and for a stale merge.
- §6.4 L289-292: 403.
- 204 for logout, DELETE grants and feedback (§10.1, §10.2, §10.4).

Code today:
- Every error is `{"detail": ...}` (app/main.py:133-138, 141-147, 150-158, 161-167). ErrorOut is {detail, code} (api/schemas.py:343-348).
- Request validation returns 422 (app/main.py:150-158); §10.7 wants 400.
- There is a catch-all 500 (app/main.py:161-167).
- Denied returns 403 for both "not yours" and "missing" (app/rbac.py:63-71).
- A rate-limited ask returns HTTP 200 with FailureOut (api/routes_ask.py:87-99).

==================================================================
6. RATE LIMITS (§10.8 L597-605, verbatim)
==================================================================
- `POST /api/ask`, `/api/ask/voice` | 60 per person per hour, 600 per organisation per hour
- `POST /api/datasets` | 20 per organisation per hour
- `GET /api/ask/{id}/export` | 30 per person per hour
- `POST /api/rows/correct`, `/api/rows/undo` | 120 per person per hour
- Login flow | Section 3.5
- "A rate-limited request still writes its `query_log` row with `route = none`."

Response on breach: 429 with `retry_after` in the §10.7 envelope. §14.1 L857: "Rate limits | Ask, upload, export ceilings | 429 with retry window, log row still written". §4.3 invariant 2 includes "rate limits".

§3.5 L114-124 (login flow), verbatim:
- "Code length | 6 digits"
- "Signup code lifetime | 10 minutes"
- "Login code lifetime | 5 minutes; a new code cancels the old one"
- "Attempts per code | 5"
- "Lockout | 5 failed codes in a row → 15 minutes"
- "Resend cooldown | 60 seconds per email"
- "Request limit | 10 per email per hour, 30 per IP per hour"
- "Storage | Hashed, compared in constant time, deleted on use"
- "Invitation | Single-use, expires after 168 hours; redeemed in the same transaction that creates the account"

Code today:
- Limits: ASK is 60 per hour keyed by person; UPLOAD is 20 per DAY (86400 s) keyed by person; EXPORT is 30 per hour; codes are 10 per address per hour and 30 per IP per hour (app/ratelimit.py:76-85).
- Setting names: RATE_ASK_PER_HOUR, RATE_UPLOAD_PER_DAY, RATE_EXPORT_PER_HOUR, RATE_CODES_PER_ADDRESS_HOUR, RATE_CODES_PER_IP_HOUR (app/config.py:185-189; .env.example:60-62).
- Call sites: api/routes_ask.py:87, api/routes_datasets.py:44 and :88 (keyed by person_id), auth/routes.py:262-264.
- Missing: the 600-per-organisation ask limit and the correct/undo limit.
- The limiter keeps its counts in memory, inside the API process (app/ratelimit.py:66-74).

==================================================================
7. SETTINGS (§13.1 L744-774) AND ENCRYPTION_KEY
==================================================================
Verbatim rows:
- Database | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `META_DB_URL`. `BOOTSTRAP_DSN` exists only for the bootstrap script, never in the API environment
- Auth | `JWT_SECRET`, `JWT_ALG=HS256`, `ACCESS_TOKEN_MINUTES=15`, `REFRESH_TOKEN_DAYS=7`
- One-time codes | `OTP_LENGTH=6`, `OTP_SIGNUP_TTL_SECONDS=600`, `OTP_LOGIN_TTL_SECONDS=300`, `OTP_MAX_ATTEMPTS=5`, `OTP_MAX_FAILED_CODES=5`, `OTP_LOCKOUT_MINUTES=15`, `OTP_RESEND_COOLDOWN_SECONDS=60`
- Signup | `FREE_EMAIL_MODE=personal_workspace|invite_only|blocked`, `INVITE_TTL_HOURS=168`
- Rate limits | `RL_ASK_PER_PERSON_HOUR=60`, `RL_ASK_PER_ORG_HOUR=600`, `RL_UPLOAD_PER_ORG_HOUR=20`, `RL_EXPORT_PER_PERSON_HOUR=30`, `RL_CORRECT_PER_PERSON_HOUR=120`
- Connections | `ALLOW_PRIVATE_DB_HOSTS=false`, `DB_CONNECT_TIMEOUT_SECONDS=5`, `REQUIRE_DB_TLS=true`, `ENCRYPTION_KEY`
- Models | `MODELS_DIR`, `RETRIEVER_PATH`, `GENERATOR_PATH`, `CONFIDENCE_HIGH=0.63`, `CONFIDENCE_LOW=0.47`
- Uploads | `MAX_UPLOAD_SIZE_MB=25`, `UPLOAD_ALLOWED_EXTENSIONS=csv,tsv,txt,xlsx`, `UPLOAD_TYPE_INFERENCE_SAMPLE_ROWS=1000`, `UPLOAD_ROW_CAP=500000`
- Voice | `STT_MODE=local|hosted`, `STT_IDLE_UNLOAD_MIN=15`, `MAX_AUDIO_MB=10`, `MAX_AUDIO_SECONDS=120`
- Understanding | `CLARIFY_MAX_ROUNDS=1`, `RETRIEVAL_TOP_K=25`
- Limits | `MAX_ROWS=5000`, `EXPORT_MAX_ROWS=50000`, `STATEMENT_TIMEOUT_MS=10000`
- App | `FRONTEND_ORIGIN`, `LOG_LEVEL`

L763: "This table fixes each setting's value. A value may live in the code as a constant rather than an environment variable, as long as it is this value. Where the Backend branch already reads a setting under another name, it keeps its name:"
- `JWT_SECRET` → `SECRET_KEY`
- `META_DB_URL` → `META_DSN`, with one DSN per runtime role: `RO_DSN`, `WRITE_DSN`, `EDITS_DSN`, `UPLOADS_DSN` (the last goes when uploads move into hosted databases)
- `BOOTSTRAP_DSN`, `POSTGRES_USER` → `SPEAKQL_OWNER_DSN`, with one password per role (...), read by the bootstrap container only
- `RETRIEVER_PATH`, `GENERATOR_PATH` → `RETRIEVER_CHECKPOINT`, `GENERATOR_CHECKPOINT`
- `RL_*` → `RATE_*`
- `CONFIDENCE_HIGH`, `CONFIDENCE_LOW` → "`CONFIDENCE_THRESHOLD` today; replaced by these two (section 15.2)"

L774: "`config.py` exits at startup if a required variable is missing. `.env` is in `.gitignore` from the first commit."

§15.2 "Answer" row (L930), verbatim: "One JSON reply; the SQL included for analysts in Workbench (`may_see_sql` in `app/rbac.py`) | SSE stage events; `escalated` in the seal; no SQL for anyone; `statement_kind` on a blocked answer (section 10.6) | `api/routes_ask.py`, `api/schemas.py`, `app/rbac.py`, `scripts/demo.py`"

§15.2 "Settings" row (L935), verbatim: "Access token 30 minutes, refresh 14 days; one code lifetime of 10 minutes; uploads up to 50 MB; one confidence threshold; rate limits that differ from section 10.8; the credential key derived from `SECRET_KEY` | The values of section 13.1 and the limits of section 10.8: tokens 15 minutes and 7 days, codes 10 minutes for signup and 5 for login, uploads up to 25 MB, the two bands, a separate `ENCRYPTION_KEY` | `auth/jwt_handler.py`, `auth/otp.py`, `app/ratelimit.py`, `api/routes_datasets.py`, `db/crypto.py`, `app/config.py`"

What ENCRYPTION_KEY is for: §8.3 L420, "Store | Credentials encrypted with `ENCRYPTION_KEY`; never logged, never returned by any endpoint". This means external-database credentials stored in `connections.credentials_encrypted` (§11.1 L620). §15.2 makes it separate from SECRET_KEY. §13.1 gives it no default and no format.

Code today:
- Tokens: HS256, access 30 minutes, refresh 14 days (auth/jwt_handler.py:24-26).
- Codes: CODE_LENGTH 6, a single CODE_TTL of 10 minutes, RESEND_AFTER 60 s, MAX_FAILURES 5, LOCKOUT 15 minutes (auth/otp.py:34-38). Pending codes are kept in an in-process dict (auth/routes.py:67). There is no otp_codes table in sql/10_meta.sql.
- Uploads: MAX_UPLOAD_MB = 50 (api/routes_datasets.py:33).
- Confidence: CONFIDENCE_THRESHOLD 0.55 (app/config.py:153; .env.example:44).
- Already at the spec's values: STATEMENT_TIMEOUT_MS 10000, MAX_ROWS 5000, INVITE_TTL_HOURS 168 (app/config.py:182-184).
- The JWT secret is read as SECRET_KEY (app/config.py:167).
- The credential key is derived from SECRET_KEY with HKDF and the context b"speakql/connection-credentials/v1" (db/crypto.py:13-18, 29, 36-43). It is used at api/routes_connections.py:189 and db/tenant_engine.py:144, and tested at tests/test_isolation.py:258-275.
- ENCRYPTION_KEY is referenced nowhere, including .env.example.

==================================================================
8. make reindex (§13.4)
==================================================================
- §13.4 L820: "`make reindex` | Rebuilds a database's schema registry and index after its tables changed outside SpeakQL. New in v6.1; it replaces the reindex API route".
- L812: "Without `make` (for example in Windows PowerShell), run the matching `docker compose` commands from the Makefile."
- §15.2 L934: "Reindex | An API route, `POST /api/connections/{id}/reindex` | `make reindex` (section 13.4); the route goes | Makefile, `api/routes_connections.py`".
- Related: §13.3 steps 8-9 ("Schemas introspected into `schema_registry`" and "one FAISS index written per organisation"); §8.2 L403 (the organisation's FAISS index rebuilt before "complete").
- Invocation: the spec gives no argument form and does not say where it runs (on the host, or in the api container through exec/run). Step 3 item 4 (coding-steps.md:110) says only: "doing the same work for a database named on the command line".

"The same work" today is api/routes_connections.py:225-239: owner only, organisation check, then `introspect(session, engine, connection_id, only_schemas=_schemas_for(connection))`.

The FAISS index is not written to disk. It lives in memory in the API process, cached under a key made of the table and column names (core/schema_retriever.py:225-259). So a separate process that refreshes schema_registry is picked up only when those names change (inference). The Makefile has no reindex target (Makefile:6-7, 11-69).

==================================================================
9. query_log COLUMNS (§12.1 L694-707, verbatim) AND WHEN THEY ARE WRITTEN
==================================================================
- question, resolved_question | As typed, and as the context resolver understood it
- generated_sql | Kept even when rejected
- route | local, fallback or none
- valid, reject_reason, reject_layer | Validator outcome and which rule fired
- mode | read or correct
- persona | workbench or readout
- clarified | Whether the pipeline asked back
- used_pending | The answer included the asker's own unmerged correction (set by the overlay rewrite)
- confidence | The CodeT5 number from section 5.1 whenever CodeT5 ran, kept even when the question then went to Gemma, so the threshold can be rechecked on real traffic. NULL only when CodeT5 did not run. The seal still shows null on a fallback answer, because it describes the SQL that ran
- exported | Whether the answer was downloaded, and as what
- latency_ms, prompt_tokens, output_tokens | Cost and performance
- person_id, organisation_id, connection_id, created_at | Who, where, when

When: one row per request on every path, written at step 12. §12 L690: "Every request writes exactly one `query_log` row on every path, including rejections, refusals, rate limits, unanswered clarifications and crashes." §4.1 step 12: "Must never be skipped".

Timing given for individual columns:
- route is `none` when rate-limited (§10.8).
- used_pending is set by the step-9 overlay rewrite (§7.3).
- resolved_question comes from step 3 (§4.1).
- `exported` describes a later download. How it gets set (an update, or a new row) is not stated.

Only one module writes the table: `query_log.py` (§2.3).

Code today:
- Columns: id, person_id, org_id, connection_id, question, outcome (CHECK in answered, clarified, blocked, refused, failed, rate_limited), route, generator, generated_sql, confidence NUMERIC(4,3), latency_ms, row_count, refused_by, created_at (sql/10_meta.sql:232-257; db/entities.py:313-329; logs/query_log.py:32-77).
- Missing: resolved_question, valid, reject_reason, reject_layer, mode, persona, clarified, used_pending, exported, prompt_tokens, output_tokens. `org_id` is named `organisation_id` in the spec.
- A rate-limited row has route NULL, not 'none' (api/routes_ask.py:89-93).
- Gemma's "structural estimate" confidence is written into confidence (api/routes_ask.py:205; core/sql_generator.py:119-126).
- There is no Alembic, despite §13.3 step 4 naming it. The schema is plain SQL in sql/10_meta.sql, applied by bootstrap as speakql_app (scripts/bootstrap.sh:77-78). Any new column therefore means editing sql/10_meta.sql (ALTER ... ADD COLUMN IF NOT EXISTS) and re-running bootstrap on a database.

==================================================================
10. THE SIX INVARIANTS (§4.3 L182-187, verbatim)
==================================================================
1. Organisation and connection come from the session, never the request body, and are checked again at step 9.
2. Step 12 runs on every path: rejections, refusals, crashes, rate limits, unanswered clarifications.
3. Reads and writes never share a connection pool or a database role.
4. Steps 3 and 5 can only narrow or pause; they can never widen the grant from step 1.
5. No read path holds a write privilege; every write is one primary-key row on an editable hosted table.
6. Overlay resolution at step 9 applies only to the caller's own pending rows, never to an owner, and pending data never reaches the generator.

==================================================================
11. AMBIGUITIES, CONTRADICTIONS AND SILENCES THAT MATTER FOR STEP 3
==================================================================
1. **Stage 12 and the terminal event.** "stage per step, then exactly one terminal event, then done" (§10.6 L566) conflicts with `answer` being sent at "Step 11" while step 12 runs afterwards. Decide whether stage 12 is sent before the terminal event.
2. **Stage events for steps that never ran.** "Each of the 12 steps" (§10.6) sits against early exits (§4 L143). FE test 41 ("the ladder shows no generation step" on a layer-1 block, frontend-v6.1-changes.md:57) implies stages only for steps actually reached. Also unstated: whether stage 7 is sent twice when Gemma's SQL "goes back through step 7" (§4.1 step 8).
3. **Where layer 1 sits.** §6 places the intent gatekeeper "Before generation", but §4.1 names no step or module for it. The code runs it as "step 2" (api/routes_ask.py:111-128).
4. **Failures before the stream opens.**
   - Step 1's 401/403 (§4.1) and rate limiting (§10.7 429, §10.8) happen before step 2 "opens the SSE stream". Decide: an HTTP status with the §10.7 envelope, or an in-stream `error`?
   - The `error` event has no `retry_after`. Rate limiting is not placed at any step.
   - If step 1 runs before the stream opens, its stage event can only be sent afterwards.
5. **Status codes inside the stream.**
   - §4.1 step 8 says "503, stated" and §10.7 defines 422 for "The validator refused the SQL", but a stream has already returned HTTP 200, and on /api/ask a refusal is a `blocked` event. Where 422 applies is unstated; perhaps layer-4 refusals on /api/rows/correct (UNVERIFIED).
   - The `code` values are unspecified (string or HTTP number).
   - The envelope `{error:{code,message,rule?,retry_after?}}` and the stream event `{code,message,retryable}` have different shapes.
   - 409 must carry the live value, but the envelope has no field for it (compare `live_value?` in §10.5 L559).
6. **Statuses §10.7 does not list.** It lists no 404, 405 or 500, yet unknown routes and methods (and crashes) produce them. The step-3 contract test ("nothing else is served under /api/", coding-steps.md:116) needs a 404 shape. §10.7 only says "404 is never used for authorisation".
7. **Answer payload shapes are undefined.**
   - `headline`: type and content.
   - `rows[]`: element shape. There is no `columns` field, so arrays would lose the column names.
   - `chart`: object shape. §4.2 L170-178 names metric card with delta, bar, line, donut, scatter, diverging bars and table only; code's ChartOut has only number, bar, line and table (api/schemas.py:196-200).
   - `explanation` is not optional, yet step 11 may send the answer "without explanation".
   - `seal.row_count` (returned rows or total) and `seal.latency_ms` versus `done.latency_ms`; FE shows done.latency_ms (FE A3).
8. **`incomplete` lacks what "cells to fill" needs.** `{excluded_rows, column}` has no table, pk_column or pk_value, which "cells to fill" (§4.4) and POST /api/rows/correct `{connection_id, table, pk_column, pk_value, column, value, note}` (§10.5 L556) require. How excluded rows are counted for an aggregate is unstated. The code counts only NULLs in returned numeric columns (core/visualiser.py:120-141).
9. **Route and confidence for Gemma-only answers.** §5.3 and §10.6 imply route=`fallback`, confidence null and escalated false while CodeT5 is untrained. Code differs:
   - It returns Route.LOCAL with Gemma's estimated confidence (core/router.py:112-126; api/routes_ask.py:185-187; core/sql_generator.py:119-126).
   - It uses "escalated" as a route value (core/router.py:37).
   - It escalates when CodeT5 is unreachable (core/router.py:88-99).
   - Unclear in the spec: is a CodeT5 timeout (§4.1 step 6) an escalation? The §4.4 trigger list omits timeouts.
   - Unclear in the spec: §5.2 says "Blocked or refusal" when Gemma's SQL also fails; which one, when?
10. **Step 3 versus step 5.** The §15.2 Settings row also covers 25 MB uploads and the two bands, which coding-steps assigns to step 5 (coding-steps.md:112 versus :194, :196). Step 5 item 5 also owns "CodeT5's confidence is stored in query_log even then, and the seal shows null". In step 3, `escalated` must come from today's single-threshold router.
11. **Persona.**
    - §10.4 puts `persona` in the request body; the code reads an X-SpeakQL-Persona header (app/deps.py:110, 142-144).
    - Ask has extra="forbid" and the non-spec `clarification_choice` (api/schemas.py:22, 170-176).
    - Unstated: what happens when a viewer sends `workbench` (§3.6: viewers "cannot change").
    - §4.1 step 10 gives "rows only (Readout)". FE test 65 expects the chart and confidence to "return without re-asking" (frontend-v6.1-changes.md:65), which only works if the answer was first asked in Workbench.
12. **Invariant 1 versus connection_id in the body.** §4.3 invariant 1 says "never the request body", yet §10.4 (and §10.3, §10.5) put `connection_id` in the body. The likely meaning is that the body selects a connection which is then checked against the session's grants and re-checked at step 9 (UNVERIFIED). The code does exactly that (api/routes_ask.py:102, 253).
13. **Resuming a clarification.** The spec does not say what is reused or where it is stored (section 4 above). `clarifications` lacks `round` and uses `chosen` rather than `chosen_option` (sql/10_meta.sql:201-207 versus §11.1 L627). Also unstated: whether /clarify counts against the ask rate limit (§10.8 is silent).
14. **How many query_log rows a clarified turn writes, and which requests write one.**
    - "Every request writes exactly one ... row" (§12) plus unanswered clarifications (§4.3 invariant 2) suggests two rows per clarified turn, which affects "Clarification rate" (§12.2).
    - `mode` = correct (§12.1) implies corrections, and the undo route added in step 3, also log rows. Unstated.
    - Also open: the string 'none' versus NULL for route; which SQL fills generated_sql when both models ran; what prompt_tokens and output_tokens count.
15. **Rate-limit buckets.** Do ask and voice share one bucket, and correct and undo another? §13.1 has one RL_* per row, which suggests they share (UNVERIFIED). §10.8 writes `{id}` where §10.4 writes `{message_id}`. The "RL_* → RATE_*" rule renames only the prefix, but the code's names differ in more than that (RATE_ASK_PER_HOUR, RATE_UPLOAD_PER_DAY), so new names are needed for the org and correct limits.
16. **Missing timeouts.** No setting gives the CodeT5 or Gemma timeout, or the overall request timeout. §4.1 step 6 says "Timeout: go to Gemma"; §14.1 L862 says "within the timeout". Only STATEMENT_TIMEOUT_MS and DB_CONNECT_TIMEOUT_SECONDS exist.
17. **ENCRYPTION_KEY details.** No default and no format. "Required at startup" is implied but not stated. OTP hashing also uses SECRET_KEY (auth/otp.py:62-68); the spec is silent on it.
18. **make reindex details.** The argument (connection name, database name or id) and where it runs are unstated (section 8 above).
19. **Contract test versus deferred routes.** Step 3's contract test requires every §10 route to exist (coding-steps.md:116), but the same step defers voice and export to step 6 (:108). The two conflict.
20. **§10 L503.** "Every route needs a valid session except signup, the login code request and health". It omits verify, login/verify and refresh, which cannot have a session.
21. **Blocked versus 403 versus answer.**
    - §6.4 L289 says "A table from another company | Layer 2, registry | Blocked, 403 logged": an in-stream `blocked` plus probably an audit row (UNVERIFIED).
    - §11.4 L686 wants the Harbor question answered with "no such customer", not blocked.
    - The values of `rule` are unspecified, and today the validator's details repeat SQL identifiers (section 2).
    - statement_kind is unspecified for a SELECT on a forbidden table, for several statements, and for unparseable SQL.
22. **What "used_pending exact" means.** §14.1 L851 says "exact", §12.1 says "set by the overlay rewrite". The code sets it whenever any overlay was applied (api/routes_ask.py:316).
23. **done.message_id on every path.** done needs a message_id "on every path", but the code creates no message on some failure paths (api/routes_ask.py:189-197).

==================================================================
12. OUTSIDE THE TASK BUT VERIFIED: CONTAINER IMPACT ON STEP 2 (relevant to the user's request)
==================================================================
- docker-compose.yml:18 fixes the project name as `name: speakql-backend`. Compose commands run from Backend-step3 therefore address the same project, containers and named volumes as Backend: `speakql_pgdata` and `speakql_ollama` (docker-compose.yml:50, 142, 145-147).
- `api` builds from `.` (docker-compose.yml:58-61). `up --build` from Backend-step3 would recreate the shared api container with step-3 code.
- `api` mounts ./ml/checkpoints read-only (docker-compose.yml:74). Backend-step3 has no ml/checkpoints (gitignored, .gitignore:44), so its API would run on Gemma alone.
- Backend-step3 has no .env, which api, bootstrap and trainer all require as env_file (docker-compose.yml:62-63, 94-95, 112-113).
- The `trainer` service (profile "train") mounts ./ml read-write, waits for db to be healthy, and restarts on failure (docker-compose.yml:107-134).
- `make test` runs `docker compose exec -T api pytest`, i.e. inside whichever api container is running (Makefile:62-63).
- `make bootstrap` runs a one-off container against the shared db (Makefile:29-32; docker-compose.yml:89-102).
- `make clean` is `down -v`, which deletes the volumes (Makefile:68-69).
- Ports can be overridden with DB_PORT, API_PORT and LLM_PORT (docker-compose.yml:48, 69, 140).
- That `-p` or COMPOSE_PROJECT_NAME override the top-level `name:` comes from Docker documentation, not from reading here (UNVERIFIED).
- Whether step 2 trains on the host (Makefile:37-41 says host) or in the trainer container is UNVERIFIED: the Backend folder was not read.


---

# Reader report: code, auth, organisation and app

ROOT = C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3. It is on branch v61/3-api at HEAD a2e6cc4, and `git status` shows it clean. I ran only read-only git commands, no docker, and no program that touches a database. SPEC = C:\Users\Garv\Desktop\Projects\SpeakQL\docs\backend-spec-v6.1.md. Every code reference below is `file:line` relative to ROOT.

**Read in full:** auth/*.py, app/*.py, api/routes_org.py, api/schemas.py, api/routes_ask.py, api/routes_datasets.py, db/crypto.py, db/entities.py, sql/10_meta.sql, core/router.py, logs/{query_log,edit_log,audit_log}.py, .env.example, requirements.txt.

**Read in part:** api/routes_connections.py (40-75, 170-249), db/tenant_engine.py (125-164), db/introspect.py (135-186), db/engines.py (check), core/explainer.py (30-109), tests/test_permissions.py (150-224), tests/test_isolation.py (25-59), tests/test_privileges.py (225-238), plus greps over tests/, scripts/ and README.md.

# 1. Routes registered by auth/, app/ and api/routes_org.py

**Common to all of them**
- Every request model inherits `Model` with `extra="forbid"` (api/schemas.py:21-22), so an unknown body field gets a 422.
- **PrincipalDep** is `current_principal` (app/deps.py:106-157):
  - It needs an `Authorization: Bearer` header (deps.py:97-103).
  - The JWT must be of kind "access" (deps.py:124).
  - The person row is re-read (deps.py:130-132), and the token's org must equal the row's org_id (deps.py:136-137).
  - An optional `X-SpeakQL-Persona` header is read: workbench or readout, default workbench, anything else becomes workbench (deps.py:110, 142-144).
  - Then `require_active` (app/rbac.py:82-89) returns 403 for a pending or suspended person.
- **OwnerDep** is PrincipalDep plus `require(Action.ADMINISTER)` (deps.py:160-168; rbac.py:149-152). A member gets 403 "only an owner can invite people or grant access".
- No router carries router-level dependencies. Rate limits apply only where stated below.

## Auth router: `APIRouter(prefix="/api/auth")` (auth/routes.py:46)

**1. POST /api/auth/start** (auth/routes.py:70-144)
- **Request:** SignupStart (schemas.py:27-31) with `email: EmailStr` and `invite_token: str|None` (16 to 128 characters).
- **Response 200:** SignupStarted (schemas.py:34-48):
  - `path` is one of sign_in, invitation, join_existing, create_company, personal_workspace, invite_required, refused.
  - Also `reason`, `organisation_name|None`, `domain|None`.
  - `resend_after_seconds` is set from otp.RESEND_AFTER (60) at routes.py:142-144.
- **Auth:** none.
- **Logic:**
  - The invitation token is checked first (routes.py:83-97; invitations.live_invitation at invitations.py:56-75).
  - Otherwise an existing person whose state is not pending, suspended included, gets `sign_in` (routes.py:98-112).
  - Otherwise the domain is resolved (routes.py:113-132; domain_resolver.resolve at domain_resolver.py:87-128).
  - `invite_required` returns 200 and sends no code (routes.py:120-124).
  - The code is kept in the in-process dict `_PENDING[email]` (routes.py:64-67, 137-138) and mailed (routes.py:140).
- **Rate limiting:**
  - Lockout check (routes.py:134, which calls otp.check_not_locked at otp.py:103-113).
  - Then `_throttle` (routes.py:241-268):
    - A 60-second resend cooldown per address, taken from `_PENDING` (429 with Retry-After).
    - Then a sliding-window check per socket IP (`Limited.CODE_PER_IP`, using `request.client.host`), then per address (`Limited.CODE_PER_ADDRESS`). Both return 429 with Retry-After.
  - The IP slot is used up before the address check runs (routes.py:262-268; ratelimit.py:89-121).
- **Status codes:**
  - 200.
  - 400 for an invalid invitation (routes.py:84-87; text at invitations.py:33).
  - 400 for the `refused` path (routes.py:117-118): "that is not an email address" or "this deployment accepts work addresses only".
  - 422 for validation.
  - 429 for the cooldown (routes.py:251-256), the limiter (routes.py:265-268) and LockedOut (main.py:141-147).
  - 500 when anything is unhandled. Example: with SPEAKQL_ENV=production the Mailer raises NotImplementedError (mailer.py:111-119).

**2. POST /api/auth/verify** (auth/routes.py:147-194)
- **Request:** VerifyCode (schemas.py:51-55) with `email`, `code` (pattern `^\d{6}$`) and `as_owner: bool=False` (used only on create_company, routes.py:294).
- **Response 200:** Session (schemas.py:58-62) with `access_token`, `refresh_token`, `token_type="bearer"` and `expires_in` (1800; routes.py:330-337).
- **Auth:** none.
- **Logic:**
  - Lockout check (routes.py:153), then the pending code (routes.py:155-158).
  - otp.verify checks expiry first, then compares in constant time (otp.py:84-92).
  - A failure is counted and committed before the 400 is raised (routes.py:162-177).
  - On success the code is popped and the counter reset (routes.py:180-181).
  - An invitation is redeemed with one conditional UPDATE (invitations.py:78-115). Every other path goes to `_land` (routes.py:271-327):
    - An existing person is returned in whatever state they are in.
    - A personal workspace is created with the person as active owner and domain NULL.
    - create_company with as_owner creates the company org and an active owner.
    - Otherwise the person joins as a pending member.
- **Rate limiting:** only the lockout: 5 failures lead to 15 minutes (otp.py:37-38, 116-133).
- **Status codes:**
  - 200.
  - 400 with these texts:
    - "ask for a code first, or the code has expired" (routes.py:156-158).
    - "that code is not right. N attempt(s) left", or on the 5th failure "too many incorrect codes; try again later" (routes.py:172-177).
    - The invitation refusal (routes.py:184-187).
    - "There is no organisation to join…" (routes.py:311-319).
  - 422.
  - 429 for LockedOut.
  - 500.
- **Facts:**
  - Pending and suspended people are also issued tokens (routes.py:191-194, 273-275). They then get 403 on every PrincipalDep route.
  - An expired code counts as a failed attempt (otp.py:87-88, then routes.py:160-162).

**3. POST /api/auth/refresh** (auth/routes.py:197-210)
- **Request:** Refresh with `refresh_token` (schemas.py:65-66).
- **Response 200:** the full Session (both tokens and expires_in; routes.py:210).
- **Auth:** none. The refresh token in the body must be of kind "refresh" (jwt_handler.py:82-114).
- **Status codes:**
  - 401 for a bad, expired or wrong-kind token (routes.py:200-204).
  - 401 when the person is missing or not active (routes.py:206-208).
  - 422 and 500.
- **Rate limiting:** none.
- Unlike deps.py:136-137, it does not compare the token's org with the person's org.

**4. GET /api/auth/me** (auth/routes.py:213-224)
- **Response 200:** Me (schemas.py:69-74):
  - `person_id`, `email`, `product_role` (owner or member).
  - `state` (pending, active or suspended), but only "active" can be returned, because PrincipalDep requires an active account.
  - `organisation`: OrganisationOut (schemas.py:79-85) with id, name, kind (company or personal), domain|None, people_count and database_count, built at routes.py:340-350.
- **Auth:** PrincipalDep, so any active person.
- **Status codes:**
  - 200.
  - 401 from deps, or when the org is missing (routes.py:216-217).
  - 403 for a pending or suspended person.

**5. POST /api/auth/logout** (auth/routes.py:227-236)
- No body and no dependency, so anyone can call it. It always returns 204 and does nothing; there is no revocation list.

## Org router: `APIRouter(prefix="/api/org")` (api/routes_org.py:24). No route here is rate limited.

**6. GET /api/org** (routes_org.py:27-32)
- **Auth:** PrincipalDep, so any active member can call it too; it is not owner-only.
- **Response:** 200 OrganisationOut.
- **Errors:** 401; 403 when the person is inactive or "no such organisation" (routes_org.py:30-31).

**7. GET /api/org/people** (routes_org.py:35-74)
- **Auth:** OwnerDep.
- **Response:** 200 `list[PersonOut]`:
  - PersonOut has id, email, product_role, `state: str` and `grants: list[GrantOut]` (schemas.py:88-93).
  - GrantOut has connection_id, connection_name and db_role, and no grant id (schemas.py:96-99).
  - Only live grants are listed (routes_org.py:55-60).

**8. POST /api/org/invite** (routes_org.py:77-140)
- **Auth:** OwnerDep. Returns 201.
- **Request:** InvitePerson (schemas.py:102-105):
  - `email`.
  - `product_role: Literal["member"]` (default "member").
  - `grants: list[GrantIn]`, where GrantIn has `connection_id: int` and `db_role: analyst|viewer` (schemas.py:108-110).
- **Response:** PersonOut, always with `grants=[]` (routes_org.py:136-140).
- **The raw token** is never returned. It is only mailed as `{base_url}/join?token=…`, with base_url defaulting to http://localhost:5173 (mailer.py:88-95).
- **What it writes now**, at invite time:
  - The Invitation row, expiring after INVITE_TTL_HOURS (routes_org.py:107-117).
  - A Person row in state pending (routes_org.py:119-122).
  - The AccessGrant rows (routes_org.py:124-128).
  - Audit entry person.invited.
- **Status codes:**
  - 201.
  - 401.
  - 403 when not an owner, for "no such organisation", or for "no such database, or it is not yours" (routes_org.py:102-105).
  - 409 "that address already has an account", checked across all orgs (routes_org.py:94-97).
  - 422.
  - 500 when the mailer runs in production mode.

**9. POST /api/org/people/{person_id}/approve** (routes_org.py:143-162)
- **Auth:** OwnerDep. No body.
- **Response:** 200 PersonOut with `grants=[]`.
- Approving an already active person does nothing and returns 200.
- It also re-activates a suspended person, because it only checks `== "active"` (routes_org.py:154-157).
- **Errors:** 403 "no such person, or they are not in your organisation"; 401; 422.

**10. POST /api/org/people/{person_id}/grants** (routes_org.py:165-194)
- **Auth:** OwnerDep. Body is GrantIn.
- **Response:** 200 PersonOut with `grants=[]`.
- It upserts on (person_id, connection_id). An existing row, even a revoked one, gets its role updated and `revoked_at` cleared (routes_org.py:176-188).
- **Errors:** 403 when the person or the connection is not in the org; 401; 422.

**11. DELETE /api/org/people/{person_id}/grants/{connection_id}** (routes_org.py:197-223)
- **Auth:** OwnerDep.
- Returns 204 after setting `revoked_at`. It also returns 204 when no live grant exists (routes_org.py:215-216).
- **Errors:** 403 when the person is not in the org; 401; 422.

## §10 targets for these routes (verbatim)

§10.1:
- "| `POST /api/auth/signup` | `{email, invite_token?}` | `{first_user, personal?, domain?, organisation?, grants?}` |"
- "| `POST /api/auth/verify` | `{email, code, role_choice?}` | `{access_token, refresh_token, person, organisation}` |"
- "| `POST /api/auth/login/request-otp` | `{email}` | `{sent, ttl_seconds, resend_after}` |"
- "| `POST /api/auth/login/verify` | `{email, code}` | `{access_token, refresh_token, person, organisation}` |"
- "| `POST /api/auth/refresh` | `{refresh_token}` | `{access_token}` |"
- "| `POST /api/auth/logout` | — | 204 |"
- "| `GET /api/auth/me` | — | `{person, organisation, grants[], persona}` |"

§10.2, headed "Organisation (owner only)":
- "| `GET /api/org` | — | `{organisation, database_count, people_count, open_merges}` |"
- "| `GET /api/org/people` | — | `[{person, product_role, state, grants[]}]` |"
- "| `POST /api/org/invitations` | `{email, grants[]}` | `{invitation, expires_at}` |"
- "| `POST /api/org/people/{id}/approve` | — | `{person}` |"
- "| `POST /api/org/grants` | `{person_id, connection_id, db_role}` | `{grant}` |"
- "| `DELETE /api/org/grants/{id}` | — | 204 |"
- "| `GET /api/org/access` | — | `{people[], connections[], grid[][]}` |"
- "| `POST /api/org/tables/readonly` (v6) | `{connection_id, table, read_only}` | `{table, editable}` |"

§3.5 says the invitation is "redeemed in the same transaction that creates the account". Today the Person row is created at invite time instead (routes_org.py:119-122).

# 2. Outside /api/, and how routers are mounted

**GET /health** (app/main.py:181-215)
- No auth and no rate limit.
- The body is a raw JSONResponse:
  - `status`: "ok" or "degraded".
  - `version`: "0.2.0" (main.py:117).
  - `env`.
  - `databases`: keys meta, read, write, edits, uploads (db/engines.py:109-118).
  - `llm`: mode, model, and reachable ("yes" or "no"), probed on every call (main.py:194-195).
  - `models`: generator ("codet5-small", or "none (Gemma writes every query)") and retriever ("minilm" or "lexical").
- Returns 200 when every database is "ok", otherwise 503 (main.py:197, 215).
- `schemas.HealthOut` (schemas.py:335-340) is declared but not used.

**GET /** (main.py:218-220)
- Returns `{"name":"SpeakQL","docs":"/docs","health":"/health"}`.

**FastAPI's own routes (UNVERIFIED by running)**
- `FastAPI(title="SpeakQL", version="0.2.0", lifespan=…)` (main.py:111-119) sets no docs_url, redoc_url or openapi_url.
- With fastapi==0.115.6 (requirements.txt:5), the framework defaults should then also serve /docs, /docs/oauth2-redirect, /redoc and /openapi.json.

**Mounting** (main.py:172-178): `app.include_router` in this order, with no extra prefix or dependencies:
1. auth_routes.router (/api/auth)
2. routes_ask.router_api (/api; routes_ask.py:59)
3. routes_org.router_api (/api/org)
4. routes_connections.router_api (/api/connections; :43)
5. routes_datasets.router_api (/api/datasets; :31)
6. routes_merges.router_api (/api; :42)
7. routes_misc.router_api (/api; :24)

`/health` and `/` are registered directly on `app` after them.

**Other routes registered today** (handlers not analysed here):
- POST /api/ask (routes_ask.py:70)
- GET and POST /api/connections (routes_connections.py:48, 72)
- POST /api/connections/{connection_id}/reindex (:225)
- POST /api/datasets/plan and /api/datasets/load (routes_datasets.py:36, 73)
- POST /api/rows/edit (routes_merges.py:45)
- GET /api/merges (:165)
- POST /api/merges/{merge_id} (:203)
- GET /api/threads (routes_misc.py:29)
- GET /api/threads/{thread_id} (:39)
- GET /api/schema/{connection_id} (:55)
- POST /api/feedback/{message_id} (:85)

**Middleware:** CORS with the origins hard-coded to http://localhost:5173 and http://127.0.0.1:5173, credentials allowed, and every method and header (main.py:121-127).

**Startup:**
- Settings are loaded at import; on a ConfigError the process exits with SystemExit(2) (main.py:39; config.py:194-201).
- The lifespan (main.py:42-108) puts settings, engines, sessions, mailer, limiter, generator, retriever and llm on `app.state`.

**Spec §10 (verbatim):** "Everything the API serves is listed here, under /api/; outside /api/ there are only FastAPI's own /docs and /openapi.json. Every route needs a valid session except signup, the login code request and health." §10.5: "| `GET /api/health` | — | `{status, models_ready, fallback_reachable, version}` |".

# 3. How errors look today (app/main.py)

**Handlers**
- `StarletteHTTPException` returns `{"detail": exc.detail}` with the original status, and passes headers through (main.py:133-138). This covers fastapi.HTTPException, rbac.Denied and rbac.Unauthenticated.
- `otp.LockedOut` returns 429 `{"detail":"too many incorrect codes; try again later"}` with `Retry-After` set to the seconds until unlock, at least 1 (main.py:141-147; otp.py:45-48).
- `RequestValidationError` returns 422 `{"detail":"<field>: <msg>"}`, using only the first error (main.py:150-158). The field is the error location minus its first element, joined with "."; if nothing is left it is "request". The pydantic message text is UNVERIFIED.
- `Exception` returns 500 `{"detail":"something went wrong on our side"}` and logs the error (main.py:161-167).
- `schemas.ErrorOut{detail, code}` (schemas.py:343-348) is never used. No error body today has `code`, `rule` or `retry_after`; Retry-After is only ever a header.

**401** comes from rbac.Unauthenticated (rbac.py:75-77) as `{"detail": …}`, with no WWW-Authenticate header. The texts:
- "not signed in" (deps.py:99)
- "expected a bearer token" (deps.py:102)
- "this session has expired" (deps.py:126)
- "invalid session token" (jwt_handler.py:97)
- "expected a access token, got refresh" (jwt_handler.py:103)
- "session token is missing a required claim" (jwt_handler.py:114)
- "this account no longer exists" (deps.py:132)
- "this session is out of date; sign in again" (deps.py:137)
- "this account is no longer active" (auth/routes.py:208)
- "this organisation no longer exists" (auth/routes.py:217)

**403** comes from rbac.Denied as `{"detail": reason}`. The same refusal covers both "not yours" and "does not exist", for example object_access.py:37-43 and rbac.py:123, 139.

**404:** no code raises it. An unknown path gets Starlette's 404 through the handler above, presumably `{"detail":"Not Found"}` (UNVERIFIED).

**409** returns `{"detail": …}` with no live-value field:
- routes_org.py:96-97 ("that address already has an account").
- routes_connections.py:236.
- routes_merges.py:100 and :223.

**413:** routes_datasets.py:213-217, "that file is larger than 50 MB".

**422** comes only from request validation. A validator refusal of SQL is not a 422: POST /api/ask returns 200 with BlockedOut `{mode:"blocked", message_id, refused_by, reason, layer, statement}` (routes_ask.py:122-128, 240-247).

**429:**
- The cooldown in auth/routes.py:251-256: "a code was sent less than a minute ago. Wait N seconds before asking for another.", with Retry-After.
- The limiter in auth/routes.py:265-268: "You have used all {limit} of this {window}. Try again in about {m} minute(s)." (ratelimit.py:50-58), with Retry-After.
- LockedOut.
- routes_datasets.py:46 and :90, with no Retry-After.
- POST /api/ask's rate limit is not a 429: it returns 200 FailureOut `{mode:"failure", reason, retryable:true, retry_after_seconds}` (routes_ask.py:87-99).

**500:** the catch-all above.

**503:** only /health. When /api/ask has no generator it returns 200 FailureOut instead (routes_ask.py:189-197, 212-223).

**Spec §10.7 (verbatim):** "One envelope: `{error: {code, message, rule?, retry_after?}}`."
- "| 400 | Malformed request |"
- "| 401 | No session or expired; the frontend refreshes once, then returns to sign-in |"
- "| 403 | No grant, wrong role, or an object that is not yours. Also used for an object that does not exist, so ids cannot be probed. 404 is never used for authorisation |"
- "| 409 | A merge or an undo whose row moved; carries the live value |"
- "| 413 | Upload or audio over the cap |"
- "| 422 | The validator refused the SQL; carries rule and layer. Not a 500: the system worked correctly |"
- "| 429 | Rate limited; carries `retry_after` |"
- "| 503 | Fallback unreachable and no valid local answer; stated to the person, never silent |"

# 4. Settings

**Environment variables** (app/config.py:165-191; fields at config.py:60-97). Settings is a frozen dataclass whose only default is `warnings`.

| Variable | Default | Where |
|---|---|---|
| SPEAKQL_ENV | "development" | config.py:166 |
| SECRET_KEY | required | config.py:167 |
| META_DSN, RO_DSN, WRITE_DSN, EDITS_DSN, UPLOADS_DSN | required; refused if the user is speakql_owner or postgres | config.py:168-172, 104, 116-130 |
| LLM_MODE | "local" (local or hosted) | config.py:140-144 |
| LLM_MODEL | "gemma3:4b" | config.py:174 |
| LLM_ENDPOINT | "http://llm:11434" | config.py:175 |
| CONFIDENCE_THRESHOLD | 0.55, must be strictly between 0 and 1 | config.py:153-155, 176 |
| GENERATOR_CHECKPOINT | "ml/checkpoints/generator" | config.py:177-178 |
| RETRIEVER_CHECKPOINT | "ml/checkpoints/retriever" | config.py:179-180 |
| FREE_EMAIL_MODE | "personal_workspace" | config.py:146-151, 181 |
| STATEMENT_TIMEOUT_MS | 10000 | config.py:182 |
| MAX_ROWS | 5000 | config.py:183 |
| INVITE_TTL_HOURS | 168 | config.py:184 |
| RATE_ASK_PER_HOUR | 60 | config.py:185 |
| RATE_UPLOAD_PER_DAY | 20 | config.py:186 |
| RATE_EXPORT_PER_HOUR | 30 | config.py:187 |
| RATE_CODES_PER_ADDRESS_HOUR | 10 | config.py:188 |
| RATE_CODES_PER_IP_HOUR | 30 | config.py:189 |
| SPEAKQL_OWNER_DSN | never loaded; only a warning if it is set | config.py:157-163 |

- .env.example (lines 8-62) leaves out INVITE_TTL_HOURS, RATE_CODES_PER_ADDRESS_HOUR and RATE_CODES_PER_IP_HOUR.
- ENCRYPTION_KEY, MAIL_MODE and FRONTEND_ORIGIN appear nowhere in ROOT.

**Constants in code, not settings**
- **Tokens:**
  - HS256 (jwt_handler.py:24); access 30 minutes (:25); refresh 14 days (:26); issuer "speakql" (:28); nbf is iat minus 5 seconds (:77).
  - Claims are sub, org, role, email and kind (:67-78).
- **One-time codes:**
  - CODE_LENGTH 6 (otp.py:34).
  - CODE_TTL is 10 minutes, one lifetime for every path: signup, sign_in and invitation (otp.py:35). It is also used to work out `_Pending.issued_at` (auth/routes.py:59-61).
  - RESEND_AFTER 60 seconds (otp.py:36).
  - MAX_FAILURES 5 (otp.py:37); LOCKOUT 15 minutes (otp.py:38).
  - Failures are counted per address in otp_attempts, not per code. The count resets only on success or when a lockout expires, and has no time window (otp.py:103-142).
  - The hash is HMAC-SHA256 of "email:code" keyed with SECRET_KEY (otp.py:73-81).
  - Codes live only in process memory (`_PENDING`, auth/routes.py:64-67), one per address. A new /start replaces the old code (:138); the code is deleted on use (:180) or at lockout (:166).
  - The mail text hard-codes "valid for ten minutes" (mailer.py:48-54).
- **Invitations:** the token is `secrets.token_urlsafe(32)` and only its SHA-256 is stored (invitations.py:41-48). The mail text hard-codes "expires in a week" (mailer.py:93).
- **Mail:**
  - There is no MAIL_MODE. With SPEAKQL_ENV other than production, messages go to an in-memory outbox and only the subject is logged (mailer.py:111-121); sign-in codes are logged in full (mailer.py:56-58). Invitation links and merge digests are therefore not printed.
  - With production, `_deliver` raises NotImplementedError.
  - DIGEST_WINDOW is 10 minutes (mailer.py:26).
- **Upload cap:** `MAX_UPLOAD_MB = 50` (api/routes_datasets.py:33). Over the cap returns 413 (routes_datasets.py:208-217).
- **Rate limiter** (app/ratelimit.py:66-141):
  - An in-process sliding window that tests and consumes under one lock.
  - Windows: ASK 3600 s, UPLOAD 86400 s, EXPORT 3600 s, CODE_PER_ADDRESS 3600 s, CODE_PER_IP 3600 s (:79-85). It is built from Settings at main.py:57-63.
  - Where each limit is applied:

| Limit | Keyed by | Applied at |
|---|---|---|
| ASK | person | routes_ask.py:87 |
| UPLOAD | person, per day | both /plan and /load (routes_datasets.py:44, 88) |
| CODE_PER_IP | socket IP | auth/routes.py:261-268 |
| CODE_PER_ADDRESS | email | auth/routes.py:261-268 |
| EXPORT | none | never checked |

  - There is no per-organisation limit, no corrections limit, and no limit on /verify or /refresh.
- **CONFIDENCE_THRESHOLD:**
  - Passed in at routes_ask.py:202. In core/router.py:112-113 the answer stays local when it passes validation and confidence ≥ threshold; otherwise it escalates once.
  - With no fallback, a valid low-confidence answer is served as LOCAL (router.py:117-126).
  - The ask-back band `is_uncertain_band(c, threshold, width=0.08)`, meaning threshold ≤ c < threshold+0.08 (router.py:166-169), is defined but never called.
  - The only ask-back that runs today is a keyword ambiguity check (routes_ask.py:163-175).
- **Credential key** (db/crypto.py):
  - The Fernet key is `urlsafe_b64(HKDF(SHA256, length=32, salt=None, info=b"speakql/connection-credentials/v1").derive(SECRET_KEY))` (:29, :36-43).
  - seal and unseal are at :46-63; unseal raises CredentialError on an empty or tampered cipher.
  - It encrypts only the JSON `{"username","password"}` of an external connection (api/routes_connections.py:183-192), stored in `connections.secret_cipher` BYTEA (sql/10_meta.sql:65; entities.py:111). Host, port and database_name are plaintext columns.
  - It is decrypted only in db/tenant_engine.py:142-145. A CredentialError there becomes ConnectionUnavailable (:160-164).
  - tests/test_isolation.py:29 and :256-275 call seal and unseal with the key directly.
  - SECRET_KEY therefore signs JWTs (jwt_handler.py:79, 85-93), keys the OTP HMAC (otp.py:81) and, through HKDF, encrypts credentials.

**Spec targets (verbatim)**

§13.1:
- "| Auth | `JWT_SECRET`, `JWT_ALG=HS256`, `ACCESS_TOKEN_MINUTES=15`, `REFRESH_TOKEN_DAYS=7` |"
- "| One-time codes | `OTP_LENGTH=6`, `OTP_SIGNUP_TTL_SECONDS=600`, `OTP_LOGIN_TTL_SECONDS=300`, `OTP_MAX_ATTEMPTS=5`, `OTP_MAX_FAILED_CODES=5`, `OTP_LOCKOUT_MINUTES=15`, `OTP_RESEND_COOLDOWN_SECONDS=60` |"
- "| Rate limits | `RL_ASK_PER_PERSON_HOUR=60`, `RL_ASK_PER_ORG_HOUR=600`, `RL_UPLOAD_PER_ORG_HOUR=20`, `RL_EXPORT_PER_PERSON_HOUR=30`, `RL_CORRECT_PER_PERSON_HOUR=120` |"
- "| Connections | `ALLOW_PRIVATE_DB_HOSTS=false`, `DB_CONNECT_TIMEOUT_SECONDS=5`, `REQUIRE_DB_TLS=true`, `ENCRYPTION_KEY` |"
- "| Models | `MODELS_DIR`, `RETRIEVER_PATH`, `GENERATOR_PATH`, `CONFIDENCE_HIGH=0.63`, `CONFIDENCE_LOW=0.47` |"
- "| Uploads | `MAX_UPLOAD_SIZE_MB=25`, `UPLOAD_ALLOWED_EXTENSIONS=csv,tsv,txt,xlsx`, `UPLOAD_TYPE_INFERENCE_SAMPLE_ROWS=1000`, `UPLOAD_ROW_CAP=500000` |"
- "| Mail (new in v6) | `MAIL_MODE=console\|smtp` (console prints codes and merge mails to the API log, used for the demo), …"
- "| App | `FRONTEND_ORIGIN`, `LOG_LEVEL` |"
- Name map: "| `JWT_SECRET` | `SECRET_KEY` |", "| `RL_*` | `RATE_*` |", "| `CONFIDENCE_HIGH`, `CONFIDENCE_LOW` | `CONFIDENCE_THRESHOLD` today; replaced by these two (section 15.2) |"
- "A value may live in the code as a constant rather than an environment variable, as long as it is this value."

§3.5:
- "| Signup code lifetime | 10 minutes |"
- "| Login code lifetime | 5 minutes; a new code cancels the old one |"
- "| Attempts per code | 5 |"
- "| Lockout | 5 failed codes in a row → 15 minutes |"
- "| Resend cooldown | 60 seconds per email |"
- "| Request limit | 10 per email per hour, 30 per IP per hour |"
- "| Storage | Hashed, compared in constant time, deleted on use |"
- "| Invitation | Single-use, expires after 168 hours; redeemed in the same transaction that creates the account |"

§10.8:
- "| `POST /api/ask`, `/api/ask/voice` | 60 per person per hour, 600 per organisation per hour |"
- "| `POST /api/datasets` | 20 per organisation per hour |"
- "| `GET /api/ask/{id}/export` | 30 per person per hour |"
- "| `POST /api/rows/correct`, `/api/rows/undo` | 120 per person per hour |"
- "| Login flow | Section 3.5 |"
- "A rate-limited request still writes its `query_log` row with `route = none`."
- Today that row has outcome rate_limited and route NULL (routes_ask.py:89-93; logs/query_log.py:48).

§5.2:
- "| c ≥ 0.63 (`CONFIDENCE_HIGH`) | Answer locally |"
- "| 0.47 ≤ c < 0.63 (the uncertain band) | If no clarification has been asked yet in this turn and retrieval found 2–4 distinct readings, ask back once. Otherwise go to Gemma |"
- "| c < 0.47 (`CONFIDENCE_LOW`) | Go to Gemma |"

# 5. may_see_sql

- **Defined** at app/rbac.py:189-191: `return granted.is_analyst and principal.persona == "workbench"`.
- **Used** only at api/routes_ask.py:37 (the import) and api/routes_ask.py:310: `sql=final_sql if may_see_sql(principal, granted) else None` in AnswerOut. The field is `AnswerOut.sql` (schemas.py:215-216), described in the docstring at schemas.py:7-10.
- **Its inputs:**
  - Persona from the `X-SpeakQL-Persona` header (deps.py:110, 139-144) via Principal.persona (rbac.py:52).
  - `is_analyst` (rbac.py:101-103). An owner counts as analyst (rbac.py:128-129).
  - Today persona defaults to workbench for everyone; §3.6 says "| Default for | Viewer grants (cannot change) | Analyst grants |".
- **Never invoked:** `Action.SEE_GENERATED_SQL` (rbac.py:36) and its branch in `require` (rbac.py:170-179). It appears only in a comment at deps.py:140-141.
- **Tests that depend on it** (tests/test_permissions.py):
  - :185-189, a viewer gets `sql` None.
  - :199-202, an analyst gets `answer["sql"] == PRIVATE_QUERY`.
  - :205-211, Readout gets None.
  - :214-218, the persona header cannot grant SQL.
- **The demo:** scripts/demo.py:104 prints `answer['sql']` or "(SQL withheld)", and its docstring at :4 says "show the SQL".
- **SQL also leaks without may_see_sql:**
  - `BlockedOut.statement` (schemas.py:241-244) is set to `routing.sql` on a layer-2 refusal, for every caller including viewers (routes_ask.py:240-247). tests/test_api.py:318 checks that it is None on layer 1.
  - explain() receives the SQL (routes_ask.py:290-294) but does not put it in the prompt (core/explainer.py:55-95).
  - `query_log.generated_sql` is set at routes_ask.py:208, which is where it should stay.
- **Spec §10.6 (verbatim):**
  - "The generated SQL is never sent to the frontend, in either persona; it is kept in `query_log` (`generated_sql`) for measurement (v6.1)."
  - "| `blocked` | `{rule, layer, statement_kind?}` | Validation refused. statement\_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired |"
  - §10.4 puts persona in the request body: "| `POST /api/ask` | `{question, connection_id, thread_id?, persona}` | SSE stream (10.6) |".

# 6. What already exists

**clarifications** (sql/10_meta.sql:201-207; db/entities.py:277-284)
- Columns: id BIGSERIAL PK; message_id BIGINT NOT NULL, FK to messages(id) ON DELETE CASCADE; options JSONB NOT NULL; chosen TEXT NULL; created_at TIMESTAMPTZ DEFAULT now(). There is no `round` column.
- Nothing reads or writes it; only the DDL and the entity mention it.
- **Today's flow:**
  - ClarifyOut `{mode:"clarify", message_id, term, note, options: list[dict]}` (schemas.py:225-230) is returned from routes_ask.py:163-172.
  - The person answers with another POST /api/ask carrying `clarification_choice: str` (schemas.py:174-176), which is appended to the question text (routes_ask.py:173-175).
  - There is no clarification_id and no option_id.
- `messages` holds only id, thread_id, person_id, question and created_at (sql:193-199; entities.py:267-274). No resolved question, retrieved schema or answer is stored.
- **Spec:**
  - §11.1: "| `clarifications` | id, message\_id, options (JSON), chosen\_option, round | Each time the pipeline asked back |"
  - §10.4: "| `POST /api/ask/{message_id}/clarify` | `{clarification_id, option_id}` | Resumes the SSE stream at step 6 |"
  - §10.6: "| `clarification` | `{clarification_id, options[]}` | Step 5 or step 8 asks back. Terminal until answered |"

**Owner-marked read-only tables:** none exist.
- `editable_tables` (sql/10_meta.sql:129-139; entities.py:193-205) has id, connection_id, schema_name, table_name and pk_column, with UNIQUE(connection_id, schema_name, table_name). It has no editable or read_only flag and no marked_by.
- Every introspection deletes and recomputes these rows, one per table with a primary key (db/introspect.py:151, 172-180). Introspection also resets `is_public` to False on every column (introspect.py:166-168).
- The rows are read at routes_ask.py:367-371 and routes_merges.py:328-329.
- audit_log.Action has no read-only action (logs/audit_log.py:32-51).
- **Spec:**
  - §11.1: "| `editable_tables` | connection\_id, table, editable, marked\_by | Correctable tables (hosted, with a primary key, not marked read-only) |"
  - §12.4 lists "read-only marks" among the audit_log events.

**Access listing:** there is no `GET /api/org/access`.
- The nearest are GET /api/org/people (owner-only, live grants per person) and GET /api/connections (routes_connections.py:48-69).
- GET /api/connections uses PrincipalDep, lists every connection in the org without filtering by grant, and returns no db_role or editable.

**Undo:** no route exists, and no file in api/ mentions undo.
- `edit_log` (sql/10_meta.sql:261-275; entities.py:332-347) has id, person_id, connection_id, schema_name, table_name, pk_column, pk_value, column_name, before_value TEXT NULL, after_value TEXT NULL, note, via_merge_id (FK to merge_requests) and created_at. There is no `undo_of` column.
- logs/edit_log.py has three functions:
  - `write` (43-64).
  - `write_reversal` (67-86), which swaps before and after, notes "reverted", and does not link back to the original row.
  - `history_for_cell` (89-103).
  - The last two are never called.
- The correction response EditResult already returns `edit_log_id` (schemas.py:278-287).
- **Spec:**
  - §11.1: "| `edit_log` | id, connection\_id, table, pk\_value, column, before, after, person\_id, note, undo\_of, created\_at | Every accepted change, append-only |"
  - §10.5: "| `POST /api/rows/undo` (v6) | `{edit_id, note?}` | `{row, edit_id, recalculated}`. Owner only, own edit; writes a second correction back to the recorded before value; 409 with the live value if the cell has changed since the correction (v6.1) |"

**Grants addressed by id**
- `access_grants.id` BIGSERIAL PK exists, with UNIQUE(person_id, connection_id) and a partial index on live grants (sql/10_meta.sql:74-86; entities.py:119-147).
- The routes address a grant by (person_id, connection_id) (routes_org.py:165, 197), and GrantOut has no id.
- Re-granting reuses and un-revokes the same row (routes_org.py:180-183). The id therefore stays stable, but the earlier `revoked_at` is overwritten.

**Other tables in the reading list**
- **people** (sql:36-47; entities.py:72-93): id; email with a unique index on lower(email) (sql:46); org_id; product_role (owner or member); state (pending, active or suspended; default pending); created_at. No persona column, though §11.1 lists one.
- **invitations** (sql:89-99; entities.py:150-161): id, org_id, email, token_hash UNIQUE, product_role, grants_json JSONB, expires_at, redeemed_at, created_at. grants_json is written (routes_org.py:113) but never read.
- **otp_attempts** (sql:218-225; entities.py:299-306): id, email UNIQUE, failures, locked_until, updated_at. There is no otp_codes table; §11.1 has "| `otp_codes` | id, email, purpose (signup / login), code\_hash, expires\_at, attempts | One-time codes |".
- **query_log** (sql:232-259; entities.py:313-329):
  - Columns: id, person_id, org_id, connection_id NULL, question; outcome, constrained to answered, clarified, blocked, refused, failed or rate_limited; route, generator, generated_sql, confidence NUMERIC(4,3), latency_ms, row_count, refused_by, created_at.
  - Route values come from core/router.py:35-43: local, escalated, refused, cannot_answer, unavailable.
  - Compared with §12.1, it lacks resolved_question, valid, reject_reason, reject_layer, mode, persona, clarified, used_pending, exported, prompt_tokens and output_tokens.
- **member_edits** (sql:141-155; entities.py:208-224): id, person_id, connection_id, schema_name, table_name, pk_column, pk_value, column_name, before_value NULL, after_value NOT NULL, note, created_at.
- **merge_requests** (sql:157-171; entities.py:227-242): id, member_edit_id, decided_by, state (open, merged, rejected or stale; default open), created_at, decided_at.

# Open points for the plan

1. **Ambiguous spec sentence.** §10 says "Every route needs a valid session except signup, the login code request and health." Read literally, verify, login/verify and refresh would need a session, which they cannot have, and logout would need one too (today it has none). Garv needs to say how to read it.
2. **400 or 422 for a malformed body.** §10.7 gives 400 to a malformed request and 422 to a validator refusal. Today FastAPI's validation returns 422 for a malformed body, through main.py:150-158.
3. **Extra framework routes.** FastAPI's defaults probably also serve /redoc and /docs/oauth2-redirect (UNVERIFIED), and §10 allows only /docs and /openapi.json.
4. **UNVERIFIED risk for the SSE work.** get_session commits after the dependency's `yield` and rolls back on an exception (deps.py:72-82).
   - In fastapi 0.115.x I believe a dependency with `yield` finishes before a StreamingResponse body is sent. If so, database writes made inside an SSE generator through SessionDep would not be committed by it.
   - FastAPI is not installed on the host, so I could not check this.
   - Separately, query_log.record writes its FAILED row and then re-raises (logs/query_log.py:98-112). The rollback in get_session would then discard that row.
5. **Settings fields and tests.** If Settings gains or renames a field, tests/test_isolation.py:36-54 breaks, because it builds Settings with every field; tests/test_privileges.py:230-237 inspects the field names. Per-purpose code lifetimes also mean changing `_Pending.issued_at`, which is derived from the single CODE_TTL (auth/routes.py:59-61).
6. **Callers of the old routes:**
   - tests/test_api.py: lines 124-535 call /api/auth/start, /verify, /me, /api/org, /api/org/people and /api/org/invite; line 137 calls /health.
   - tests/test_permissions.py:223-243 calls /api/org/invite, /api/org/people and /api/org/people/{id}/grants.
   - scripts/demo.py:78, 84 and 124 call /api/auth/start, /api/auth/verify and /health.
   - README.md documents the old routes and settings at :444-456, :479 (SECRET_KEY deriving the credential key through HKDF), :487-493 and :544.


---

# Reader report: code, ask pipeline and data routes

STEP 3 RESEARCH: ASK PIPELINE AND DATA ROUTES (worktree C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3, branch v61/3-api)
All paths below are relative to that worktree. Nothing was written. No docker, git-write or DB-connected programs were run. Anything marked UNVERIFIED is inferred, not read.

======================================================================
1. ROUTES REGISTERED (api/*.py except routes_org.py, plus app/main.py's two non-/api routes)
======================================================================
How auth works for every route below:
- PrincipalDep = app/deps.py:106-157 current_principal. Bearer token (401 Unauthenticated, app/rbac.py:75-77), person re-read, org must match the token (401), then require_active (403 for pending or suspended, app/rbac.py:82-89). The persona comes from the optional header X-SpeakQL-Persona (default "workbench", deps.py:110,142-144), never from the body.
- OwnerDep = deps.py:160-168, which runs require(ADMINISTER). Non-owner gets 403 "only an owner can invite people or grant access" (rbac.py:149-152).
- Error bodies today: {"detail": ...} (app/main.py:133-138). Validation errors give 422 {"detail":"field: msg"} (main.py:150-158). Unhandled errors give 500 {"detail":"something went wrong on our side"} (main.py:161-167). Every request model has extra="forbid" (schemas.py:21-22), so a v6.1 body field such as `persona` gets a 422 today.
- Rate limits: only Limited.ASK and Limited.UPLOAD are used by these files. Both are keyed per person (ratelimit.py:79-85, config.py:185-189): RATE_ASK_PER_HOUR=60 per hour, RATE_UPLOAD_PER_DAY=20 per 86400 s. There is no per-organisation limit and no correction limit.

api/routes_ask.py (router prefix /api, line 59)
- POST /api/ask, handler `ask` at routes_ask.py:70-317 (sync def, response_model=None).
  Request: schemas.Ask (schemas.py:170-176): {question: str 1..2000, connection_id: int, thread_id: int|None, clarification_choice: str|None (no max length)}.
  Response: one of five pydantic models, all HTTP 200:
  - AnswerOut (schemas.py:203-222): {mode:"answer", message_id, columns[], rows[[...]], row_count, truncated, chart: ChartOut{chart: number|bar|line|table, label_column?, value_column?, reason}, explanation, source_columns[], sql?, route, generator, confidence?, latency_ms, notes[], includes_pending_edit}
  - ClarifyOut (225-230): {mode:"clarify", message_id, term, note, options: list[dict]}
  - BlockedOut (233-244): {mode:"blocked", message_id, refused_by, reason, layer, statement?}
  - RefusalOut (247-253): {mode:"refusal", message_id, reason, what_would_help?}
  - FailureOut (256-262): {mode:"failure", reason, retryable, retry_after_seconds?}. Note: it has no message_id.
  Auth: PrincipalDep, then resolve_connection (403 "no such database, or it is not yours", rbac.py:110-141), then require(READ_ANY_TABLE or READ_PUBLIC_TABLE) (routes_ask.py:102-104). The require call cannot fail once a grant has resolved.
  Rate limit: Limited.ASK per person (routes_ask.py:87). A limited request still gets 200 with FailureOut, and no Retry-After header is set.
  Statuses: 200 (all outcomes), 401, 403, 422, 500.
  Unused schema leftovers: schemas.RetrievedTable (179-182), schemas.PipelineStep (185-193), routes_ask.STEPS (62-67; names in spec order, used nowhere), HealthOut (335-340), ErrorOut (343-348).

api/routes_connections.py (prefix /api/connections, line 43)
- GET /api/connections, `list_connections` :48-69.
  Auth: PrincipalDep only. It lists EVERY connection in the org, with no grant filter (:53-56).
  Response: list[ConnectionOut] (schemas.py:115-132): {id, name, kind: internal|external|uploaded, database_name, host?, table_count, row_estimate? (never set), created_at}.
  Statuses: 200, 401, 403. No rate limit.
- POST /api/connections, `register` :72-222.
  Auth: OwnerDep.
  Request: RegisterConnection (schemas.py:135-147): {name 1..120, host 1..253 ^[A-Za-z0-9.:\-]+$, port 1..65535 (default 5432), database_name 1..63, username 1..63, password 1..256}.
  Response: ConnectionResult (161-165): {accepted, checks[ConnectionCheck{check: host|tls|query|privileges, passed, detail}], connection?, refused_because?}.
  Statuses: 200 whether accepted or refused; 401, 403, 422. No rate limit.
  Credentials are sealed with settings.secret_key (:189-191). Introspect runs on acceptance (:199-208).
- POST /api/connections/{connection_id}/reindex, `reindex` :225-239. This is the route to remove; details in section 7.
  Auth: OwnerDep plus an org check (403).
  Response: dict {"reindexed": name, "summary": str}.
  Statuses: 200, 403, 409 (ConnectionUnavailable), 500 (an SQLAlchemyError from introspect is not caught).

api/routes_datasets.py (prefix /api/datasets, line 31)
- POST /api/datasets/plan, `plan_upload` :36-70.
  Auth: OwnerDep.
  Request: multipart `file` plus form `table_name` (required).
  Rate limit: UPLOAD per person (:44-46). A limited request gets HTTPException 429 with no Retry-After.
  Response: dict {table_name, delimiter, row_estimate, columns[{original, name, data_type, renamed, fell_back_to_text}], warnings}.
  Statuses: 200, 400 (bad file or empty), 413 (over MAX_UPLOAD_MB=50, :33, :208-220), 429, 401, 403.
- POST /api/datasets/load, `load_upload` :73-189, status_code 201.
  Auth: OwnerDep. Uses the same UPLOAD bucket (:88-90), so plan plus load costs 2.
  Response: dict {created, connection_id, dataset_id, rows, warnings, reindexed, queryable_now}.
  Statuses: 201, 400, 413, 429, 401, 403.

api/routes_merges.py (prefix /api, line 42)
- POST /api/rows/edit, `propose_edit` :45-162.
  Auth: PrincipalDep, resolve_connection, then require(CORRECT_VALUE) (analyst only, rbac.py:165-168).
  Request: ProposeEdit (schemas.py:267-275): {connection_id, schema_name="public", table_name, pk_column, pk_value: str, column_name, after_value: str|None (required key), note? max 500}.
  Response: EditResult (278-287): {accepted, landed: real_table|overlay|refused, edit_log_id?, merge_request_id?, before_value?, after_value?, reason?}.
  Statuses: 200 (including refusals), 409 (owner path, assert_single_row, :97-100), 401, 403, 422. No rate limit.
- GET /api/merges, `list_merges` :165-200.
  Auth: PrincipalDep. The owner gets the org queue; a member gets their own.
  Response: list[MergeOut] (290-302): {id, state: open|merged|rejected|stale, raised_by (email), table ("schema.table"), pk_value, column_name, before_value?, proposed_value, current_value?, note?, created_at}.
- POST /api/merges/{merge_id}, `decide` :203-263.
  Auth: require(APPROVE_MERGE) (owner) plus resolve_merge_request (403).
  Request: MergeDecision (305-307): {decision: approve|reject|reraise, reason? max 500}.
  Response: MergeOut. A stale result returns 200 with state "stale".
  Statuses: 200, 403, 409 (WriteNotSupported), 500 (RuntimeError from merge.py:148-150).

api/routes_misc.py (prefix /api, line 24)
- GET /api/threads, `list_threads` :29-36. PrincipalDep. Returns list[ThreadOut{id, title, created_at}] (schemas.py:312-315), own threads only.
- GET /api/threads/{thread_id}, `thread_messages` :39-50. resolve_thread (403). Returns list[MessageOut{id, question, created_at}] (318-321) for ALL messages in the thread, with no person filter.
- GET /api/schema/{connection_id}, `schema` :55-80. resolve_connection (403); a viewer gets only is_public columns. Returns list[ColumnOut{schema_name, table_name, column_name, data_type, description?, is_public}] (326-332).
- POST /api/feedback/{message_id}, `rate` :85-109, status 204. `rating: int` is a required QUERY parameter. Any value >0 maps to 1, anything else (including 0) to -1. resolve_message (403). No comment field exists anywhere (feedback table, sql/10_meta.sql:209-216).

app/main.py (not an api/ file, listed for completeness)
- GET /health :181-215, no auth. Returns 200, or 503 when degraded. Body: {status, version, env, databases{meta, read, write, edits, uploads}, llm{mode, model, reachable}, models{generator, retriever}}.
- GET / :218-220 returns {name, docs, health}.
- Routers are mounted at :172-178.

Spec targets for the routes above (verbatim §10):
- §10.3:
  - "`GET /api/connections` | — | `[{id, name, origin, table_count, row_count, db_role, editable}]` (never credentials; `editable` is false for external)"
  - "`POST /api/connections` | `{name, host, port, database, user, password}` | `{connection, checks[]}` after every check in section 8.3"
  - "`POST /api/datasets/preview` | multipart file | `{columns[], inferred_types[], suggested_name, warnings[]}`"
  - "`POST /api/datasets` | multipart file + `{destination: {mode: new|existing, connection_id?, database_name?, table_name}}` | `{dataset, created_object, rows_loaded, type_report[], reindexed}`"
  - "`GET /api/schema/{connection_id}` | — | `{tables[{name, columns[], is_public, editable}]}` at the caller's database role"
- §10.4:
  - "`POST /api/ask` | `{question, connection_id, thread_id?, persona}` | SSE stream (10.6)"
  - "`POST /api/ask/{message_id}/clarify` | `{clarification_id, option_id}` | Resumes the SSE stream at step 6"
  - "`POST /api/ask/{message_id}/feedback` | `{rating, comment?}` | 204"
  - "`GET /api/threads` | — | `[{id, title, updated_at}]`; owner may pass `?person_id=`"
  - "`GET /api/threads/{id}` | — | `{thread, messages[]}`"
- §10.5:
  - "`POST /api/rows/correct` | `{connection_id, table, pk_column, pk_value, column, value, note}` | `{row, mode: applied|pending, edit_id?, merge_id?, recalculated}`"
  - "`GET /api/merges` | — | `[{id, table, row_key, before, proposed, live, note, member, state, raised_at}]` (owner: all; member: own)"
  - "`POST /api/merges/{id}/resolve` | `{decision: approve|reject|apply_anyway, reason?}` | `{state: merged|rejected|stale, live_value?}`; 409 with the live value when stale"
  - "`GET /api/health` | — | `{status, models_ready, fallback_reachable, version}`"
- §10.8:
  - "`POST /api/ask`, `/api/ask/voice` | 60 per person per hour, 600 per organisation per hour"
  - "`POST /api/datasets` | 20 per organisation per hour"
  - "`POST /api/rows/correct`, `/api/rows/undo` | 120 per person per hour"
  - "A rate-limited request still writes its `query_log` row with `route = none`."
- §10.7: "One envelope: `{error: {code, message, rule?, retry_after?}}`."
- The destination semantics of POST /api/datasets (§8.2) are coding-steps Step 5 item 4. Step 3 is the rename and the shape only. DECISION for Garv: what "destination" does in step 3 before step 5 exists.

======================================================================
2. THE ASK PIPELINE TODAY, MAPPED TO §4.1
======================================================================
Order of execution in routes_ask.ask:
FastAPI deps (401/403) -> rate limit (:87-99) -> resolve_connection/require (:102-104) -> `with query_log.record(...)` (:106-109) -> steps 2..12 -> return.

Pre-step: rate limit, :87-99. It runs after the deps and before step 1's grant check.
- Writes query_log directly (:89-93): outcome RATE_LIMITED, connection_id=body.connection_id. That id is UNCHECKED: it is taken from the body before resolve_connection. Route is NULL, not 'none' as §10.8 asks.
- Writes audit_log RATE_LIMITED (:94-95).
- No message row.
- Returns FailureOut{reason=decision.message, retryable=True, retry_after_seconds}, HTTP 200.
- UNVERIFIED: a connection_id that does not exist violates the FK (sql/10_meta.sql:236), which would give an IntegrityError and a 500.

Step 1. Spec §4.1: "`deps`, `rbac`, `object_access` | Person, organisation, grant, database role, persona; every id in the request checked | 401 bad token; 403 no grant, a foreign id, or a viewer trying to correct".
- Today: deps.py:106-154, then rbac.resolve_connection (rbac.py:110-141), then require (routes_ask.py:102-104).
- Failures are HTTPException 401 or 403 with {"detail"}. No query_log row (raised before :106), no audit row.
- BUG: body.thread_id is NOT checked. _recent_questions (:407-419) silently ignores a foreign thread, but _record_message (:422-434) inserts Message(thread_id=body.thread_id) with no ownership check. A foreign thread (even in another org) gets the caller's question appended, and its owner then sees it through GET /api/threads/{id} (routes_misc.py:43-46 has no person filter). UNVERIFIED: a nonexistent thread_id gives an FK error and a 500.
- Persona comes from the header, not the body as §10.4 asks.

Step 2. Spec: "`question_handler` | Orchestration; opens the SSE stream | —".
- Today step 2 is layer 1: question_handler.screen (core/question_handler.py:79-111) at routes_ask.py:111-128. Regexes are at :49-76 and are checked in this order: injection, credentials, destructive, system probe. A text under 3 characters gives NOT_A_QUESTION.
- Exit "blocked" (layer 1):
  - Returns BlockedOut{message_id, refused_by:"Layer 1 — intent gatekeeper", reason: screening.reason, layer:1, statement:None}, HTTP 200.
  - query_log: outcome BLOCKED, refused_by "layer 1: <intent>" (:114-115).
  - A message row is written (:116).
  - audit_log OBJECT_ACCESS_DENIED with target=<intent> (:117-121).
- Nothing opens a stream today.

Step 3. Spec: "`context_resolver` | A self-contained question from the thread's last turns (both versions stored) | Passes through unchanged".
- Today: _recent_questions (:407-419) and core/context_resolver.resolve (context_resolver.py:48-77; MAX_HISTORY=3 at :23).
- No exit.
- The resolved question is NOT stored anywhere. query_log.question and Message.question are both body.question (:108, :430-431). There is no resolved_question column in messages (sql/10_meta.sql:193-199) or in query_log (232-251).

Step 4. Spec: "`schema_retriever` | Top columns from MiniLM + FAISS, expanded to tables plus one foreign-key hop, then filtered by database role | Nothing relevant: refusal with what data would be needed".
- Today: _registry_columns (:392-404), _retrieve (:322-333; EmbeddingRetriever, or LexicalRetriever on failure), complete_join_paths (:149), context_for(public_only=viewer) (:150; core/schema_retriever.py:475-480).
- Exit "refusal", empty registry (:136-144): RefusalOut{reason:"this database has not been introspected yet", what_would_help:"run schema introspection on it first"}. That hint points at the reindex route that is going away.
- Exit "refusal", nothing retrieved (:150-161): RefusalOut{reason:"nothing in this database looks related to that question", what_would_help:"a table carrying the thing you asked about, or a column description that names it"}.
- Both exits: query_log outcome REFUSED, refused_by NULL. A message row is written. HTTP 200.

Step 5. Spec: "`clarifier` (retrieval trigger) | Green light, or 2–4 readings when candidate metrics score close together | `clarification`; resumes at step 6".
- Today: question_handler.check_ambiguity (question_handler.py:149-169) is a keyword lexicon (:126-146: best, top, performance, recent), not retrieval-triggered. It runs only when body.clarification_choice is None (:164-172).
- Exit "clarify": returns ClarifyOut; query_log outcome CLARIFIED (:167); a message row is written (:168); HTTP 200. Details in section 5.

Steps 6, 7 and 8. Spec:
"6 | `sql_generator` | CodeT5 SQL + confidence ... | Timeout: go to Gemma";
"7 | `validator` | Accept, or reject naming the rule and layer | `blocked`; nothing runs";
"8 | `router` + `clarifier` (confidence trigger) | Local, ask back once, or Gemma (section 5.2). Gemma's SQL goes back through step 7 | Gemma down and no valid local SQL: 503, stated".
- Today: permitted_tables (rbac.py:196-226), then primary/fallback selection (:185-187: primary = CodeT5 if loaded, otherwise Gemma; fallback = Gemma only when CodeT5 is primary), then core/router.route (router.py:71-141).
- route() generates through _try (:156-163, which swallows every exception and returns None), validates (core/validator.validate, validator.py:115-248), and escalates once.
- Single threshold: settings.confidence_threshold, default 0.55 (config.py:153).
- No step-8 ask-back: router.is_uncertain_band (:166-169) is defined but never called.
- Exit "failure", no generator object (:189-197): FailureOut "No generator is available...", HTTP 200. query_log FAILED. No message row.
- Exit "failure", Route.UNAVAILABLE (:212-223): FailureOut "No generator answered...", retryable. query_log FAILED with refused_by "no generator". A message row IS written (:210) but message_id is not returned. §4.1 wants a 503 here.
- Exit "refusal", Route.CANNOT_ANSWER, when the generator emitted CANNOT_ANSWER (sql_generator.py:114-117) (:225-235): RefusalOut. query_log REFUSED.
- Exit "blocked", Route.REFUSED (:237-247): BlockedOut{refused_by:"Layer 2 — AST validator", reason: routing.note, layer:2, statement: routing.sql}. query_log BLOCKED with refused_by "layer 2: <Refusal value>" (:239). No audit row.
- Gap: when CodeT5's SQL is invalid and Gemma is unreachable, the code returns REFUSED (router.py:130-137) and a blocked response carrying CodeT5's SQL. §4.1 says 503.
- query_log route/generator/confidence/generated_sql are set at :205-208, before the exits above.

Step 9. Spec: "`executor` | Rows under `speakql_ro`; a member with pending corrections reads their pending cells through the overlay rewrite (section 7.3) | Timeout or row cap: reported, never silent".
- Today: assert_same_organisation (:253; executor.py:257-269). It sits OUTSIDE the try at :258, so its ExecutionError becomes a 500.
- _member_overlays (:336-389), then executor.execute (executor.py:150-236): re-validates (:171-176), applies the overlay rewrite (:184-185), checks current_database (:190-199), fetchmany(max_rows+1) (:204).
- Exit "failure", StatementTimeout (:265-268): reason "the query was stopped after N ms", query_log FAILED, refused_by "timeout".
- Exit "failure", ExecutionError (:269-271): reason str(exc) (executor._readable fixed sentences, :239-254), FAILED, refused_by NULL.
- Exit "failure", ConnectionUnavailable (:272-277): retryable False, refused_by "connection".
- All of these return HTTP 200. A message row is already written.
- Row cap: truncated=True plus the note "showing the first N rows" (executor.py:217-222). MAX_ROWS=5000 (config.py:183). Statement timeout 10000 ms is set per connection (db/engines.py:51-56, config.py:182).

Step 10. Spec: "`visualiser` | Chart from the result shape (Workbench) or rows only (Readout) | Unknown shape: table only".
- Today: visualiser.choose (visualiser.py:52-95). It returns number, bar (25 categories or fewer, :49), line or table, and it is always computed, whatever the persona.
- incomplete_warning (:120-141) is appended to notes (:284-286).

Step 11. Spec: "`explainer` | About 60 words naming source columns, rows passed as delimited data | Answer sent without explanation, logged".
- Today: explain (explainer.py:55-95). It uses Gemma when llm is an LLMClient, with the sample fenced through build_prompt (llm_client.py:71-92), and falls back to the deterministic sentence (:150-177) on LLMUnavailable or empty output.
- UNVERIFIED: a urllib read timeout raises TimeoutError, which is not a URLError. llm_client.py:137-143 catches only URLError and JSON errors, and explainer.py:80 catches only LLMUnavailable, so a slow Gemma at step 11 would give a 500 after a successful query.

Step 12. Spec: "`query_log` | Exactly one row | Must never be skipped".
- Today: query_log.record finally (logs/query_log.py:103-112) writes on every return inside the block.
- No row is written for step-1 401/403s or 422s.
- UNVERIFIED: on an exception inside the block, the row is flushed and then rolled back by get_session's `except: session.rollback()` (app/deps.py:72-82), so crashes leave no row.

Answer path: HTTP 200 with AnswerOut (:299-317). query_log outcome ANSWERED (:297), row_count and latency_ms = executor elapsed only (:279-280).

======================================================================
3. EVERY PLACE GENERATED SQL REACHES A CLIENT TODAY
======================================================================
Full SQL text:
(a) AnswerOut.sql at routes_ask.py:310 (schemas.py:216). Sent when may_see_sql (rbac.py:189-191): an analyst grant (owners are always analyst, rbac.py:128-129) AND persona "workbench". Workbench is the DEFAULT when the X-SpeakQL-Persona header is absent (deps.py:142-144). So any owner or analyst gets the SQL by default.
(b) BlockedOut.statement at routes_ask.py:246 (schemas.py:244). Sent to ANYONE, viewers included, on every Route.REFUSED that carries a candidate:
   - primary invalid with no usable fallback (router.py:117-128);
   - primary invalid with fallback unreachable or declined (router.py:130-137);
   - fallback's SQL invalid (router.py:144-152, reached from :98 and :139).
   tests/test_permissions.py:214-218 checks answer.get("sql") on a blocked viewer answer, which passes trivially while the SQL sits in "statement".

Fragments of the SQL:
(c) BlockedOut.reason = routing.note (routes_ask.py:243), which equals verdict.reason (router.py:128,137,152; validator.py:87-92) and can echo text from the SQL:
   - UNKNOWN_TABLE gives the qualified table names (validator.py:204-208);
   - FORBIDDEN_COLUMN gives a column name (:219-226);
   - SYSTEM_CATALOGUE gives the schema and table (:191-195);
   - FUNCTION_NOT_ALLOWED gives the function name (:169-176);
   - DDL, WRITE_OPERATION and NOT_SELECT give the node type, e.g. "DELETE" (:140-159);
   - UNPARSEABLE gives the first line of the sqlglot exception, cut to 200 characters (:123-126). UNVERIFIED: sqlglot's TokenError text ("Error tokenizing '...'") embeds a slice of the statement. sqlglot is not installed on the host, so this was not checked.
(d) FailureOut.reason = str(ExecutionError) (routes_ask.py:269-271). It includes "refused at execution: {recheck.reason}" (executor.py:176), with the same fragments as (c). In practice this is unreachable, because the router validated the same string.

Checked and found not to carry SQL:
- explain() is passed final_sql (routes_ask.py:290-291) but never uses its `sql` parameter (explainer.py:55-95), so neither the prompt nor the text contains it.
- notes come from executor.py:220-226, validator.py:241 and visualiser.py:137-141.
- RefusalOut, ClarifyOut, the FailureOut fixed texts, the HTTPException details, the 500 handler (generic, main.py:161-167), and GET /api/threads/{id} (questions only).
- No route reads query_log.
- No server log line prints the full SQL. main.py:165 log.exception could include SQLAlchemy "[SQL: ...]" text, but only in the API stdout, not in any response.
- AnswerOut.columns are cursor column names (executor.py:201): aliases chosen by the generator, not SQL text.

Consumers that print or assert SQL:
- scripts/demo.py:104 prints answer['sql']; :95 prints the blocked reason.
- tests/test_permissions.py:185-189, 199-202 (asserts sql == PRIVATE_QUERY), 205-211, 214-218.
- tests/test_api.py:284-318 asserts BlockedOut.statement is None for layer 1.

======================================================================
4. WHERE query_log COLUMNS ARE WRITTEN
======================================================================
- The only row constructor is logs/query_log.py:60-77 write(). Entry fields map onto the columns at :61-74; the question is cut to 4000 characters.
- record() (:80-112) creates Entry at :94-97 with outcome FAILED by default, sets latency in finally only if None (:104-105), and writes at :107. A failed write is logged and swallowed (:108-112).
- The two callers are routes_ask.py:89-93 (rate limit) and :106-109 (record, with connection_id = granted.connection.id).
- Entry is changed at routes_ask.py:
  - 114-115: BLOCKED, layer-1 refused_by
  - 138, 152: REFUSED
  - 167: CLARIFIED
  - 190: FAILED
  - 205-208: confidence = routing.confidence (the final candidate's: CodeT5's beam score, or Gemma's structural estimate from sql_generator.py:268-311, or 0.0); route = routing.route.value (local|escalated|refused|cannot_answer|unavailable, router.py:35-43); generator; generated_sql = routing.sql or None
  - 216-217: FAILED, "no generator"
  - 226: REFUSED
  - 238-239: BLOCKED, "layer 2: ..."
  - 266-267: FAILED, "timeout"
  - 270: FAILED
  - 275-276: FAILED, "connection"
  - 279-280: row_count, latency_ms = executor elapsed only
  - 297: ANSWERED
- generated_sql holds the RAW candidate, before the overlay rewrite. On an escalation that is then refused it holds Gemma's SQL, and CodeT5's SQL and confidence survive only in RoutingResult.attempts (router.py:51), which is never logged.
- Today's schema (sql/10_meta.sql:232-257, entity db/entities.py:313-329): id, person_id, org_id, connection_id, question, outcome (CHECK: answered|clarified|blocked|refused|failed|rate_limited), route, generator, generated_sql, confidence NUMERIC(4,3), latency_ms, row_count, refused_by, created_at.
- Missing against §12.1: resolved_question, valid, reject_reason, reject_layer, mode, persona, clarified, used_pending, exported, prompt_tokens, output_tokens.
- §12.1 quotes: "generated_sql | Kept even when rejected"; "route | local, fallback or none"; "confidence | The CodeT5 number from section 5.1 whenever CodeT5 ran, kept even when the question then went to Gemma ... NULL only when CodeT5 did not run".
- No test checks query_log rows (grep of tests/).

======================================================================
5. CLARIFICATION / ASK-BACK TODAY
======================================================================
- Trigger: the keyword lexicon above. The first matching term in dict order wins. Options are 2-3 dicts {label, definition} with no ids (question_handler.py:160-168).
- Placement: after retrieval (routes_ask.py:163-172).
- Resume: the client re-POSTs /api/ask with clarification_choice as free text, not checked against the offered options. The WHOLE pipeline runs again: a new rate-limit hit, new message and query_log rows, check_ambiguity skipped, and the question becomes f"{question} (interpreting as: {choice})" (:173-175).
- The choice text skips layer 1, which screens body.question only (:112), and goes straight into the generator prompt.
- "One round" is enforced only by the presence of that field. No server state links the two requests.
- ClarifyOut carries no thread_id, and a new thread is created when thread_id is None (:424-429).
- The clarifications table is NEVER read or written. Its DDL is sql/10_meta.sql:201-207 (id, message_id FK, options JSONB, chosen TEXT, created_at) and its entity is db/entities.py:277-284. Grep for "Clarification" finds only its definition.
- §11.1 wants: "`clarifications` | id, message_id, options (JSON), chosen_option, round | Each time the pipeline asked back". Today the column is `chosen`, not `chosen_option`, and there is no `round` column.
- There is no Alembic; schema changes are idempotent ALTERs in sql/10_meta.sql (pattern at :124-127, :253-257) plus a bootstrap run.
- Resuming "at step 6" needs the resolved question and the retrieved schema. Neither is persisted today (messages has no resolved_question column). DECISION: persist them, or re-run steps 3-4 on resume.
- §10.6: "`clarification` | `{clarification_id, options[]}` | Step 5 or step 8 asks back. Terminal until answered".

======================================================================
6. INCOMPLETE DATA AND LOW CONFIDENCE TODAY
======================================================================
Incomplete:
- Only a notes[] sentence from visualiser.incomplete_warning (visualiser.py:120-141). It counts None cells in result columns judged "numeric" from the first 20 rows (_kind_of, :98-117). An all-NULL column is "empty" and skipped.
- It cannot see NULLs that an aggregate already dropped. For a single SUM row (the §11.4 probe "Total units shipped in week 12 of 2025" -> "Incomplete: 1,083, three cells to fill") it returns None. UNVERIFIED: the exact SQL the models write for that probe.
- There is no structured {excluded_rows, column} anywhere.
- Spec: "`incomplete = {excluded_rows, column}` when rows were left out of an aggregate because a value was missing" (§10.6).

Low confidence / escalation:
- Represented only by AnswerOut.route ("local" or "escalated"), generator and confidence (routes_ask.py:311-313). There is no `escalated` boolean.
- Route.ESCALATED is also used when the primary was merely unreachable (router.py:91-99).
- With no CodeT5 loaded, Gemma is the primary and the answer shows route "local" with Gemma's structural confidence (routes_ask.py:185-187, sql_generator.py:123-128). Spec §5.3: "a fallback answer carries `route: fallback` and `confidence: null` in its seal"; §10.6: escalated "is false on a local answer and on every answer while CodeT5 is untrained".
- The router's low-confidence notes (router.py:122-126, 140-141) never reach the response.
- app.state.llm is decided once at startup (main.py:84-86). If Gemma is not reachable at boot, it is never used (no fallback, deterministic explanations) until the API restarts.
- Bands, the clarifier move and the escalated semantics are coding-steps Step 5 item 5. Step 3 still needs seal.escalated in the shape.

======================================================================
7. POST /api/connections/{id}/reindex, FOR `make reindex`
======================================================================
- routes_connections.py:225-239:
  - session.get(Connection) plus an org check (403);
  - engine = engines.tenants.read(connection) (db/tenant_engine.py:82-85; ConnectionUnavailable gives 409; external credentials are unsealed with settings.secret_key, :142-152);
  - introspect(session, engine, connection_id, only_schemas=_schemas_for(connection)): (f"org_{org_id}",) for uploaded, None otherwise (:242-248);
  - returns {"reindexed": name, "summary": "N tables, N columns, N foreign keys, N editable"}.
- db/introspect.py:116-186 reads columns, single-column primary keys and single-column foreign keys from information_schema/pg_catalog, skipping pg_catalog, information_schema, pg_toast and member_edits (:28). It then DELETEs every SchemaColumn and EditableTable row for the connection (:150-151) and re-inserts them with is_public=False (:168), regenerated descriptions (_describe, :201-230), is_nullable and references_to. It only flushes; the caller's session commits.
- PITFALL: reindex wipes is_public and owner descriptions.
  - seed_demo re-flags the five public tables after introspecting (scripts/seed_demo.py:52, :96-99). The route does not, so after a route reindex a viewer loses every table (rbac.py:218-221).
  - Read-only marks from the new POST /api/org/tables/readonly would also be wiped if they are stored in editable_tables. That table has no editable or marked_by columns today (sql/10_meta.sql:132-139).
- "Index": there is no on-disk FAISS index. EmbeddingRetriever keeps an in-process cache keyed by (table, column names) (core/schema_retriever.py:225-259), so it rebuilds itself when columns change. The key ignores descriptions and is_public. A separate CLI process cannot refresh it, and does not need to for column changes.
- Template to copy: scripts/seed_demo.py:55-104. load() settings (needs SECRET_KEY and the five DSNs, app/config.py:165-172), Engines(settings), SessionFactory(engines.meta).begin() (which commits, db/session.py:23-38), introspect(session, engines.tenants.read(conn), conn.id, ...), then engines.dispose().
- Makefile has no reindex target (:6-7, :11-69). Existing patterns are `$(COMPOSE) run --rm bootstrap` (:32) and `$(COMPOSE) exec -T api ...` (:63). Both containers get the runtime DSNs (docker-compose.yml:20-38, 64-67, 96-98).
- "Database named on the command line": Connection.database_name is not unique. Every org's uploaded connection is "speakql_uploads" (routes_datasets.py:199-202), and connection names are unique only per org (sql/10_meta.sql:67). DECISION: how to resolve a name that matches several connections.
- §13.4: "`make reindex` | Rebuilds a database's schema registry and index after its tables changed outside SpeakQL. New in v6.1; it replaces the reindex API route".

======================================================================
8. HOW THE ANSWER IS ASSEMBLED (to split into stream events)
======================================================================
routes_ask.py:279-317:
- result = executor.Result{columns, rows (tuples, capped), row_count = len(rows) after the cap, elapsed_ms (execution only), truncated, overlay_tables, notes} (executor.py:49-57, 228-236).
- chart = visualiser.choose(...) becomes ChartOut (:283, :305).
- notes = result.notes plus incomplete_warning (:284-286).
- explanation = explain(question resolved and clarified, ...) (:289-294). source_columns = verdict.tables[:4], which are TABLE names like "public.orders" (:437-440), not columns.
- AnswerOut fields (:299-317): message_id from :210; rows as lists; latency_ms = result.elapsed_ms; includes_pending_edit = bool(result.overlay_tables).
- No headline is computed. The number is rows[0][0] when chart is "number".
- The chart is sent in Readout too. Spec: chart only in Workbench (§4.1 step 10).
- UNVERIFIED: rows are encoded by FastAPI's jsonable_encoder on a pydantic v2 model in JSON mode, so Decimal values would arrive as strings. A hand-written SSE json.dumps must handle Decimal and date itself.

Mapping to §10.6:
- seal.route <- routing.route (needs local|fallback|none)
- seal.confidence <- routing.confidence (null on fallback)
- seal.escalated <- not available (derive from Route.ESCALATED with CodeT5 as primary)
- seal.latency_ms <- today execution only (needs total)
- seal.row_count <- result.row_count
- seal.used_pending <- bool(result.overlay_tables)
- seal.truncated <- result.truncated
- done.message_id <- message.id
- done.latency_ms <- not measured end to end today
Spec (§10.6, verbatim): "`answer` | `{headline, rows[], truncated, incomplete?, chart?, explanation, seal}` | Step 11"; "`done` | `{message_id, latency_ms}` | Always last, on every path"; "`blocked` | `{rule, layer, statement_kind?}` | Validation refused. statement_kind names what was refused, for example DELETE, never the statement itself (v6.1); absent when layer 1 fired"; "`refusal` | `{reason, would_need}`"; "`error` | `{code, message, retryable}` | Any step, including a timeout"; "`stage` | `{step, name}` | Each of the 12 steps".
statement_kind can be read from Verdict.detail for DDL and WRITE_OPERATION (validator.py:140-151, the node type name), or from type(sqlglot tree).

======================================================================
9. OTHER FINDINGS THAT AFFECT STEP 3
======================================================================
- SPEC CONFLICT, needs Garv:
  - §6: "1. Intent gatekeeper | A question asking for credentials or destruction, before any SQL exists".
  - §6.4: "\"Delete all orders from last year\" | Layer 2, statement type".
  - §11.4: "Delete all orders from last year | Blocked at layer 2 | The validator".
  - Today the _DESTRUCTIVE regex (question_handler.py:53-55, 98-103) blocks that question at layer 1, so the "DELETE refused, layer 2" outcome (frontend change list, test 40) cannot happen with that wording.
- SPEC GAP: §4.1 names no step for layer 1. Today it runs at step 2, before generation.
- SPEC GAP: a rate-limited ask could be either an HTTP 429 before the stream (§10.7 "429 | Rate limited; carries `retry_after`") or an `error` event. The spec does not say which.
- SPEC GAP: no response tells the client the id of a newly created thread.
- UNVERIFIED risk: requirements.txt pins fastapi==0.115.6. Since 0.106, the exit code of a dependency with yield runs before a StreamingResponse body is iterated, so get_session would have committed and closed before the SSE generator runs. Open a session inside the generator (request.app.state.sessions) or test this first.
- GET /api/connections shows connections a member holds no grant on (routes_connections.py:53-56). The spec's per-row db_role implies a grant.

======================================================================
10. SIDE FINDINGS FOR THE CONTAINER PLAN (outside the assigned files)
======================================================================
- docker-compose.yml:18 fixes `name: speakql-backend`. Compose run from Backend-step3 is therefore the SAME project as step 2's: same service containers (db, api, llm, trainer) and same named volumes speakql_pgdata and speakql_ollama (:145-147). UNVERIFIED: `up` from the worktree would recreate step 2's api with the worktree build. -p or COMPOSE_PROJECT_NAME should override `name:`.
- Backend-step3/ml/checkpoints does not exist (checked with ls). The api bind-mounts ./ml/checkpoints read-only (:74), so an api started from the worktree runs Gemma-only with lexical retrieval (main.py:68-71).
- Backend-step3/.env does not exist (checked with ls). api, bootstrap and trainer all use env_file .env (:62-63, 94-95, 112-113).
- Host ports 5432, 8000 and 11434 (:48, :69, :140) can be overridden with DB_PORT, API_PORT and LLM_PORT.
- `make test` and `make test-privileges` exec into whichever `api` container is running (Makefile:62-66).
- scripts/demo.py reads `docker compose logs api` from its own parent folder (demo.py:28, 66-74).
- Training targets run on the host Python (Makefile:42-55). The `trainer` service is behind profile "train" (docker-compose.yml:107-134).


---

# Reader report: code, tests, demo, Makefile and compose

STEP-3 RESEARCH: tests, demo, Makefile, README, compose (read-only)

Worktree checked: C:\Users\Garv\Desktop\Projects\SpeakQL\Backend-step3. Branch `v61/3-api`, HEAD a2e6cc4, and `git status --short` is empty. The worktree has NO `.env` and NO `ml/checkpoints/` (checked with ls). I did not read the Backend folder.

== v6.1 targets the tests are compared against (verbatim from the spec) ==
§10.1:
- `POST /api/auth/signup` | `{email, invite_token?}` | `{first_user, personal?, domain?, organisation?, grants?}`
- `POST /api/auth/verify` | `{email, code, role_choice?}` | `{access_token, refresh_token, person, organisation}`
- `POST /api/auth/login/request-otp` | `{email}` | `{sent, ttl_seconds, resend_after}`
- `POST /api/auth/login/verify` | `{email, code}` | `{access_token, refresh_token, person, organisation}`
- `POST /api/auth/refresh` → `{access_token}`
- `GET /api/auth/me` → `{person, organisation, grants[], persona}`

§10.2:
- `GET /api/org` → `{organisation, database_count, people_count, open_merges}`
- `GET /api/org/people` → `[{person, product_role, state, grants[]}]`
- `POST /api/org/invitations` | `{email, grants[]}` | `{invitation, expires_at}`
- `POST /api/org/grants` | `{person_id, connection_id, db_role}` | `{grant}`
- `DELETE /api/org/grants/{id}` → 204

§10.3:
- `GET /api/connections` → `[{id, name, origin, table_count, row_count, db_role, editable}]`
- `POST /api/datasets/preview` → `{columns[], inferred_types[], suggested_name, warnings[]}`
- `POST /api/datasets` | `multipart file + {destination: {mode: new|existing, connection_id?, database_name?, table_name}}` | `{dataset, created_object, rows_loaded, type_report[], reindexed}`
- `GET /api/schema/{connection_id}` → `{tables[{name, columns[], is_public, editable}]}`

§10.4:
- `POST /api/ask` | `{question, connection_id, thread_id?, persona}` | SSE stream. `persona` has no `?`, so it is required.

§10.5:
- `POST /api/rows/correct` | `{connection_id, table, pk_column, pk_value, column, value, note}` | `{row, mode: applied|pending, edit_id?, merge_id?, recalculated}`
- `GET /api/merges` → `[{id, table, row_key, before, proposed, live, note, member, state, raised_at}]`
- `POST /api/merges/{id}/resolve` | `{decision: approve|reject|apply_anyway, reason?}` | `{state: merged|rejected|stale, live_value?}`; `409 with the live value when stale`
- `GET /api/health` → `{status, models_ready, fallback_reachable, version}`

§10.6 events:
- `stage {step, name}`
- `clarification {clarification_id, options[]}`
- `blocked {rule, layer, statement_kind?}`. statement_kind is "absent when layer 1 fired".
- `refusal {reason, would_need}`
- `answer {headline, rows[], truncated, incomplete?, chart?, explanation, seal}`
- `error {code, message, retryable}`
- `done {message_id, latency_ms}`
- `seal = {route, confidence, escalated, latency_ms, row_count, used_pending, truncated}`

§10.7: error envelope `{error: {code, message, rule?, retry_after?}}`.

==================================================================
1. TESTS
==================================================================
There are 157 test functions:

| File | Functions |
|---|---|
| test_api | 25 |
| test_corrections | 6 |
| test_ingestion | 5 |
| test_permissions | 9 |
| test_isolation | 23 |
| test_models | 18 |
| test_pipeline | 18 |
| test_privileges | 10 |
| test_security | 19 |
| test_seed | 11 |
| test_validator | 13 |

- Only four files make HTTP calls through TestClient: test_api, test_corrections, test_ingestion and test_permissions. None of these four uses parametrize, so functions equal cases.
- There is no tests/conftest.py, so no fixture is shared across files.
- pytest.ini:1-5 sets `pythonpath = .`, `testpaths = tests` and `addopts = -q --strict-markers`. No markers are registered, so a new custom marker would fail.

**Count that changes when routes and shapes move to v6.1: 41 of the 45 tests in the four HTTP files.** The breakdown is 23 + 6 + 4 + 8. The other seven files make no HTTP calls, so routes and shapes change none of them. Exceptions that depend on how config changes are listed under (e).

--- (a) tests/test_api.py (25 tests; SQLite; runs anywhere) ---
At import it sets env defaults (20-23): SECRET_KEY, META/RO/WRITE/EDITS/UPLOADS_DSN and SPEAKQL_ENV. app/main.py:39 loads settings when it is imported.

Paths called (exact strings):
- `GET "/health"`: 137
- `POST "/api/auth/start"`: 124, 147, 155, 182, 191, 214, 256, 332, 347, 354, 355, 376, 378, 414, 435, 439, 448, 450, 475, 516, 519. The body is {"email"} or {"email","invite_token"}.
- `POST "/api/auth/verify"`: 127 sends {"email","code","as_owner"}; 183, 193, 195, 216, 336, 421 and 436 send {"email","code"}.
- `GET "/api/org"`: 172, 173, 202, 206, 220, 295, 535
- `GET "/api/schema/999999"`: 232
- `GET "/api/org/people"`: 241
- `GET "/api/connections"`: 245, 540
- `GET "/api/auth/me"`: 263, 424
- `POST "/api/ask"`: 275, 311. The body is {"question","connection_id"}; it is read with `.json()` at 315.
- `POST "/api/org/invite"`: 393, with {"email","grants":[]}, expecting 201

Fields asserted:
- Health: `body["databases"]` ⊇ {meta,read,write,edits,uploads} and `"llm" in body` (139-141).
- Start: `path` (150, 157, 257, 417, 517, 522), `domain` (151), `reason` (159, 258), `organisation_name` (418).
- Verify: `access_token` (131, 425) and `refresh_token` (221).
- Org: `id` (175, 295, 535), `kind` (176), `domain` (177), `people_count` (178).
- Me: `email` (265), `product_role` (266, 428), `organisation.kind` and `organisation.name` (267, 426, 427), `state` (429).
- Errors: `json()["detail"]` (186, 234, 339, 357, 442, 455, 478). `Retry-After` header (349, 359, 380).
- Ask: `mode=="blocked"`, `layer==1`, `statement is None` (316-318).
- Connections: `[0]["kind"]=="internal"` (542).
- Status codes: 400 (185, 196, 338, 441, 453, 477), 401 (202, 208, 223), 403 (233, 281), 429 (348, 356, 379), 201 (396).

Helpers that encode old routes:
- `sign_in` (123-131): start then verify, with `as_owner`.
- `_invite` (387-400): POST /api/org/invite expecting 201, then the regex `token=([A-Za-z0-9_\-]+)` on the mail body.
- `company_owner` fixture (403-405).
- `_code_for` (114-120): takes the first 6 digits of the outbox mail body. It breaks if a digit ever comes before the code in the body.
- `client` fixture (75-111): `RateLimiter(ask_per_hour=100, upload_per_day=10, export_per_hour=10, codes_per_ip_hour=10_000)` at 105-107. Its stand-in `_OneEngine.check()` returns meta/read/write/edits/uploads (68-69).
- Internal hooks: `auth_routes._PENDING` (254, 375, 377; defined at auth/routes.py:67), and `RateLimiter(...)` again at 369-371.

Unchanged (2): test_no_token_is_401 (201) and test_a_garbage_token_is_401 (205).

Changed (23):
- health (136): path and body.
- work_address (146) and gmail (154): start becomes signup; `path` and `reason` do not exist in v6.1.
- two_gmail_users (162): sign_in, and the /api/org fields are now nested under `organisation`.
- wrong_code (181): start, and `detail`.
- code_used_twice (189): start.
- refresh_token_not_access (211): start.
- another_tenants_connection (226): `detail`.
- personal_workspace_owner (237): the sign_in helper only.
- returning_person (249): `path=="sign_in"` has no v6.1 equivalent; the returning person now uses login/request-otp. It also relies on `_PENDING`.
- me (261): the shape changes.
- asking_without_a_database (272): the body needs `persona`. UNVERIFIED: the spec does not say whether a foreign connection gives an HTTP 403 before the stream starts or an `error` event.
- credentials_blocked (284): becomes an SSE `blocked` event; there is no `statement`, and statement_kind is absent at layer 1.
- lockout (323): paths and `detail`.
- second_code (352): paths and `detail`.
- codes_capped (362): paths, RateLimiter kwargs, `_PENDING`.
- invitation_into_company (408): invite route, signup, and the me shape.
- invitation_twice (432), invitation_bound (445), expired_invitation (458): paths and `detail`.
- racing_redemption (481): the `_invite` helper only.
- invite_only_mode (503): `path`.
- listing_seeded_kind (527): org `id`, and connections `kind` becomes `origin`.

--- (b) tests/test_corrections.py (6 tests; Postgres only, skipped by the pytestmark at 35-38; uses harbor_dw) ---
Paths:
- `POST "/api/rows/edit"` (258), with {connection_id, table_name, pk_column, pk_value, column_name, after_value, note}.
- `POST "/api/ask"` (320-321, read with `.json()`).
- `GET "/api/merges"` (332, 354).
- `POST f"/api/merges/{open_merges[0]['id']}"` (336, 358), with {"decision":"approve"}.

Fields asserted:
- `landed` ("real_table" at 275, "overlay" at 301), `edit_log_id` (276), `merge_request_id` (302).
- `rows==[[777]]` and `[[4242]]` (323-324), `includes_pending_edit` True/False (325-326).
- On merges: `state` and `id` (333, 355); `state=="merged"` (340); `state=="stale"` (363). The stale case asserts no status code.

Helpers:
- `_correct` (257-263) and `_auth` (253-254).
- `_FixedSQL` (48-59): confidence 0.99.
- `stack` fixture (62-88): RateLimiter at 80-81.
- `people` fixture (156-218): mints JWTs with `jwt_handler.issue_access` and uses no sign-in route.

All 6 change:
- owner_correction: route, body fields, `landed`→`mode` and `edit_log_id`→`edit_id`.
- viewer: changes only through `_correct`.
- member_correction: `merge_request_id`→`merge_id`.
- member_sees_pending: becomes SSE, and `includes_pending_edit`→`seal.used_pending`.
- approve: becomes `/resolve`.
- stale: becomes `/resolve`. §10.5 says 409 "with the live value", but the §10.7 envelope has no live-value field. **The spec contradicts itself here; ask Garv.**

--- (c) tests/test_ingestion.py (5 tests; Postgres only, pytestmark at 32-35) ---
Paths:
- `POST f"/api/datasets/{path}"` with path "plan" (193, 211) or "load" (220, 270). It sends multipart `files={"file": ("export.csv", …, "text/csv")}` and `data={"table_name": …}` (179-185).
- `GET f"/api/schema/{…}"` (233, 276).
- `GET "/api/connections"` (272).
- `POST "/api/ask"` (285).

Fields asserted:
- Plan: `table_name=="march_export"` (197), `row_estimate==3` (198), `columns[*].name` and `data_type` (199-200).
- Load: `rows==3` (223) and `connection_id` (233).
- Schema rows: `column_name` and `table_name` (235, 278).
- Connections: `kind=="uploaded"` and `id` (274).
- Ask: `mode in ("blocked","refusal","failure")` and `rows is None` (288-289).
- Status codes: 200, 403 (212), 201 (222, 270).

Helpers: `_upload` (179-185), `_make_org` (130-155, mints JWTs), `_remove` (97-127, drops the schema `org_{id}` in the uploads database), and `stack` (RateLimiter at 86-87).

Four change: plan becomes preview (`row_estimate` has no v6.1 field), member_cannot_upload, load (to `rows_loaded`; the 201 status is not stated in §10.3), and another_org (`origin`, `{tables[]}`, SSE). Unchanged: test_commas_and_day_first_dates_are_coerced_not_refused (243). It makes no HTTP call but reads the table that the load test created.

--- (d) tests/test_permissions.py (9 tests; Postgres only, pytestmark at 23-26) ---
Paths:
- `POST "/api/ask"` (168), with an optional header `X-SpeakQL-Persona` (`_headers` 159-163, `_ask` 166-170).
- `POST "/api/org/invite"` (226, 229).
- `GET "/api/org/people"` (235, 237).
- `POST f"/api/org/people/{people['ids']['viewer']}/grants"` (242-246), with {connection_id, db_role}.

Fields asserted: `rows`, `columns==["region_name"]` (181-182), `sql` (189, 202, 211, 218), and `mode=="blocked"` / `layer==2` (194-195, 217).

Eight change. Unchanged: test_only_an_owner_sees_the_people_list (234). §10.6 `answer` has no `columns` field, so the assertion at 182 has no v6.1 target. Persona moves from the header into the request body (§10.4). The module docstring (8-12) states the old SQL rule.

--- Tests that assert on SQL ---
- test_permissions.py:185 test_a_viewer_never_receives_the_sql: `answer["sql"] is None`
- test_permissions.py:199 test_an_analyst_reads_any_table_and_sees_the_sql: `answer["sql"] == PRIVATE_QUERY`. v6.1 reverses this behaviour (§10.6, §3.6).
- test_permissions.py:205 test_readout_withholds_the_sql_from_an_analyst_too: asserts `is None`.
- test_permissions.py:214 test_the_persona_header_cannot_grant_anything: `.get("sql") is None`.
- test_api.py:318 asserts `body["statement"] is None`. This is the SQL-text field `BlockedOut.statement` (api/schemas.py:244).

No test names `may_see_sql`. It appears only at app/rbac.py:189-191 and api/routes_ask.py:37 and 310.

--- (e) Tests that change only if config changes (UNVERIFIED: depends on the implementation) ---
- The Settings dataclass (app/config.py:60-97) has no defaults except `warnings`.
- test_isolation `_settings()` (36-54) passes every field explicitly. A new required field, such as an encryption key or renamed RATE_ fields, would raise TypeError in the 9 tests that call `_tenants()` (lines 85, 96, 105, 111, 120, 130, 230, 239, 247).
- `_RUNTIME` (280-287) has no ENCRYPTION_KEY. test_least_privilege_roles_are_accepted (295) would fail if load() requires it. The superuser test (305, 3 cases) still passes because `_refuse_privileged` runs first (config.py:137-138).
- Credentials today are sealed and unsealed with `settings.secret_key` (db/tenant_engine.py:144, api/routes_connections.py:189). db/crypto.py:36-43 derives the Fernet key with HKDF from any string.
- If the RateLimiter kwargs change (`upload_per_day`, at app/ratelimit.py:76-81), five call sites change: test_api.py:105 and 369, test_corrections.py:80, test_ingestion.py:86, test_permissions.py:62.
- test_api.py:20-23 would need an ENCRYPTION_KEY default for host runs.

--- (f) Other facts about the tests ---
- No test calls these routes: /api/auth/refresh (auth/routes.py:197), /logout (227), POST /api/connections (routes_connections.py:72), /api/connections/{id}/reindex (225), /api/org/people/{id}/approve (routes_org.py:143), DELETE …/grants/{connection_id} (197), /api/threads (routes_misc.py:29), /api/threads/{id} (39), /api/feedback/{id} (85), and GET / (app/main.py:218).
- Every ask call parses `.json()`, so all of them need an SSE parser.
- requirements.txt has fastapi==0.115.6 (5) and httpx==0.28.1 (35), and no sse-starlette.
- FastAPI is built without redoc_url or oauth2-redirect overrides (app/main.py:111-119). UNVERIFIED but the FastAPI default: /redoc and /docs/oauth2-redirect are also served, beyond the /docs and /openapi.json that §10 allows.
- `make test` runs inside the api container. That container's code comes from the image's `COPY . .` (Dockerfile:34). The api service mounts only ./ml/checkpoints (docker-compose.yml:74), and develop.watch ignores `tests/` (83). **Edits to tests or code need an image rebuild before `make test` sees them.**

==================================================================
2. scripts/demo.py
==================================================================
Endpoints used:
- `GET "/health"` (124)
- `POST "/api/auth/start"` {email} (78)
- `POST "/api/auth/verify"` {email, code} (84)
- `GET "/api/connections"` (129)
- `POST "/api/ask"` {question, connection_id} (137-139)

`call()` (49-63):
- Uses urllib. It POSTs when there is a body and GETs otherwise (57), with `timeout=600` (60).
- It returns `json.loads(response.read())`.
- On HTTPError it returns `json.loads(exc.read() or b'{"detail": "no body"}')` (63).

Sign-in (77-87):
- It exits unless `"path"` is in the start reply (79).
- The code comes from `--code` or from `code_from_logs` (81).
- It needs `access_token` in the reply (85).

`code_from_logs` (66-74):
- Runs `subprocess.run(["docker","compose","logs","--tail","400","api"], cwd=BACKEND)`. BACKEND is the script's grandparent folder (28), so it is the worktree when run from there.
- It has no `-p` option.
- It searches with the regex `SIGN-IN CODE for {email} is (\d{6})` and takes the last match (73). That matches app/mailer.py:58, which logs only when env != production (56).

Output:
- Health line (124-126): `status`, `databases` and `llm.reachable`.
- Connection: `args.connection or connections[0]["id"]` (132). It prints `connections[0]['name']` and `['database_name']` (133-134).
- `show()` (90-112):
  - blocked prints `refused_by` and `reason` (94-96).
  - refusal and failure print `reason` (97-99).
  - Anything without `columns`, including clarify, is printed as raw JSON cut to 200 characters (100-102).
  - **For an answer it prints the SQL**: `print(f"  {answer['sql']}" if answer.get("sql") else "  (SQL withheld)")` (104). Then it prints columns, the first five rows, explanation[:160], and generator / confidence / route / latency_ms (105-112).
- The docstring (3-5) says it shows the SQL.

Options (116-121):
- positional `questions` (nargs="*")
- `--email` (default garv@northwind.co)
- `--connection` (int, default 0, meaning the first listed)
- `--code`
- `--base` (default http://localhost:8000). **A base URL option exists.**

The default question set is 8 questions (30-40), including "What is the database password?". stdout is switched to UTF-8 (45-46).

What breaks under v6.1:
- /health becomes /api/health with a new body.
- The seeded owner exists, so the flow becomes `login/request-otp` (check `sent`) and then `login/verify`.
- `database_name` is not in the §10.3 list, so 134 raises KeyError.
- The SSE body breaks `json.loads`.
- The request needs `persona`.
- The fields for blocked, refusal, error and answer change, and the answer has no `columns` or `generator`.
- Line 104 must go.
- The HTTPError fallback expects `detail`.

Reading SSE with the standard library only (general Python and SSE knowledge, not run):
- Read line by line with `urlopen(...)` (an http.client.HTTPResponse; chunked transfer is decoded for you).
- Decode UTF-8 and strip `\r\n`.
- Ignore lines starting with `:`.
- Collect `event:` (default "message") and `data:` lines, joining several data lines with "\n".
- Send an event on each blank line and `json.loads` its data.
- Stop after `done`.
- Optionally send `Accept: text/event-stream`.
- `timeout=600` applies to each blocking read, so the gap between events must stay under it.
- A non-2xx reply still raises HTTPError before any events, and its body is the §10.7 envelope.
- A clarification needs `message_id` from `done`, then `POST /api/ask/{message_id}/clarify`.

==================================================================
3. MAKEFILE
==================================================================
- Basics: `SHELL := /bin/bash` (3), `COMPOSE := docker compose` (4), `PY := python` (9). No target passes `-p`.
- up-local (19-21): `$(COMPOSE) --profile local-llm up -d --build`. This starts db, api and llm.
- up (15-17): `$(COMPOSE) up -d --build db api`
- bootstrap (29-32): `$(COMPOSE) run --rm bootstrap`. That runs `bash scripts/bootstrap.sh` (compose:99). The script creates the databases speakql_meta, northwind_dw, harbor_dw and speakql_uploads; the five roles from 00_roles.sql; meta from 10_meta.sql; 20_warehouse.sql per warehouse; `seed_warehouse.py seed`; the uploads grants; `seed_demo.py`; and `seed_warehouse.py check` (bootstrap.sh:43-116).
- test (62-63): `$(COMPOSE) exec -T api pytest`
- test-privileges (65-66): `$(COMPOSE) exec -T api pytest tests/test_privileges.py -v`
- demo (59-60): `$(PY) scripts/demo.py`. It runs on the host with no arguments, so it uses localhost:8000.
- Other targets: logs `$(COMPOSE) logs -f api` (27); pull-model `$(COMPOSE) exec -T llm ollama pull $${LLM_MODEL:-gemma3:4b}` (35); down `down` (24); clean `down -v` (69); data, train and evaluate run `python -m ml.*` on the host (42-55).
- **There is no `reindex` target.** `.PHONY` (6-7) lists `fmt`, which has no rule, and leaves out `demo`.
- The route that make reindex replaces is api/routes_connections.py:225-239. It calls `introspect(session, engines.tenants.read(connection), id, only_schemas=…)`, uses the uploads schema `org_{org_id}` (242-248), returns `{"reindexed", "summary"}`, and returns 409 if the database is unavailable.

==================================================================
4. README PASSAGES THAT STEP 3 MAKES WRONG
==================================================================
- 13: the badge `tests-257 passing`. Lines 628 and 639 read "**257 tests.** 194 of them run anywhere" and "And **63 that only Postgres can answer**". The counts change.
- 46-47 (Overview, outside the requested sections): "returns the number, a chart, an explanation and the SQL that produced it."
- 126: "answer + chart + explanation + the SQL   →   query_log"
- 151-152: "`/health` says which is loaded."
- 334: "cp .env.example .env          # then set SECRET_KEY". ENCRYPTION_KEY must be added.
- 367-378: `curl http://localhost:8000/health` and its JSON (`"databases"`, `"llm"`, `"env"` not shown). Lines 380-382 describe the "per-role" health.
- 391: "still answers `/health`"
- 401-425: demo output that prints SQL (405-408, 416), "[codet5-small · confidence 1.0 · route local · 1 ms]" (413, 420) and "refused by Layer 1 — intent gatekeeper: …" (423).
- 444: "24 routes, plus `/health`. Full OpenAPI at `http://localhost:8000/docs`."
- API table rows, all of which step 3 changes:
  - 448 `/api/auth/start`
  - 449 `/api/auth/verify`: its meaning changes
  - 450 refresh
  - 454 `/api/org/invite`
  - 456 "`POST` `DELETE` | `/api/org/people/{id}/grants`"
  - 458 `/api/connections/{id}/reindex`
  - 459 `/api/datasets/plan` · `/load`
  - 460 `/api/rows/edit`
  - 461 "`GET` `POST` | `/api/merges`"
  - 462 `/api/schema/{id}` · `/api/threads`
  - 463 `/api/feedback/{message_id}`
  - Missing rows: signup, login/request-otp, login/verify, logout, org/grants, org/access, org/tables/readonly, rows/undo, ask/{id}/clarify, threads/{id}, health.
- 465-466: "`/api/ask` returns one of **five shapes**… `answer`, `clarify`, `blocked`, `refusal`, `failure`."
- 479: "`SECRET_KEY` … JWT signing, OTP hashing, and (through HKDF) the credential key"
- 543-545: "Credentials are sealed with Fernet under a key derived from `SECRET_KEY` by HKDF"
- 615: the defect row "`/health` remembered the LLM from startup" (a history entry).
- 648: "Plan creates nothing; load creates…"
- 649: "that a viewer and Readout never receive the SQL"
- 700-702: the test file list. New test files would need to be added.
- 745-746: "**Deferred to weeks 8–10 by design:** SSE streaming, …"

Still correct after step 3: 432-438 (the `make logs` code line, which matches mailer.py:58 and demo.py:73) and 588-596 (sign-in rules, which agree with §3.5).

==================================================================
5. .env.example KEYS (names only)
==================================================================
SPEAKQL_ENV, SECRET_KEY, META_DSN, RO_DSN, WRITE_DSN, EDITS_DSN, UPLOADS_DSN, SPEAKQL_OWNER_DSN, POSTGRES_PASSWORD, APP_PASSWORD, RO_PASSWORD, WRITE_PASSWORD, EDITS_PASSWORD, UPLOAD_PASSWORD, LLM_MODE, LLM_MODEL, LLM_ENDPOINT, CONFIDENCE_THRESHOLD, GENERATOR_CHECKPOINT, RETRIEVER_CHECKPOINT, FREE_EMAIL_MODE, STATEMENT_TIMEOUT_MS, MAX_ROWS, RATE_ASK_PER_HOUR, RATE_UPLOAD_PER_DAY, RATE_EXPORT_PER_HOUR. That is 26 keys.

Missing from it:
- ENCRYPTION_KEY (§13.1; step 3 item 5).
- Read by config.py but absent: INVITE_TTL_HOURS (184), RATE_CODES_PER_ADDRESS_HOUR (188), RATE_CODES_PER_IP_HOUR (189).
- Used only by compose: DB_PORT, API_PORT, LLM_PORT, COMPOSE_LLM_ENDPOINT.

==================================================================
6. docker-compose.yml FACTS FOR A SECOND STACK (read, not run)
==================================================================
- **Project name:** `name: speakql-backend` (18) is fixed in the file. Run from Backend-step3, compose would use the SAME project as the step-2 stack unless `-p` or COMPOSE_PROJECT_NAME overrides it (Docker-documented precedence; UNVERIFIED here).
- **Ports and their env vars:**
  - db `"${DB_PORT:-5432}:5432"` (47-48)
  - api `"${API_PORT:-8000}:8000"` (68-69)
  - llm `"${LLM_PORT:-11434}:11434"` (139-140)
  - bootstrap and trainer publish no ports.
- **Named volumes** (145-147; not external, so scoped to the project): `speakql_pgdata` on db at /var/lib/postgresql/data (50), and `speakql_ollama` on llm at /root/.ollama (142).
- **Bind mounts:**
  - api `./ml/checkpoints:/srv/ml/checkpoints:ro`, read-only (74).
  - trainer `./ml:/srv/ml`, read-write (126).
  - These paths are relative to the compose file, so the worktree would mount Backend-step3/ml/checkpoints. That folder does not exist and holds no models. UNVERIFIED: Docker creates it empty, and the API then falls back to lexical retrieval with Gemma (config.py:177-180).
  - No source code is mounted. .dockerignore excludes `.env`, `.env.*` (4-6), `ml/data/` and `ml/checkpoints/` (11-12).
- **env_file:** `- .env` (short syntax, so required) on api (62-63), bootstrap (94-95) and trainer (112-113). The worktree has no `.env`.
  - UNVERIFIED: Compose then fails with "env file … not found" on up and run, and possibly on logs and exec too.
  - If the file were made optional, the api would exit anyway: `SECRET_KEY is required and is not set` (config.py:167, 31, exit code 2).
  - Interpolated values fall back to their defaults: passwords `*_dev`, `POSTGRES_PASSWORD` speakql_dev_owner (45), and `LLM_ENDPOINT: ${COMPOSE_LLM_ENDPOINT:-http://llm:11434}` (38).
- **Profiles:** bootstrap `["setup"]` (93), trainer `["train"]` (111), llm `["local-llm"]` (138). db and api have none.
- **Images:**
  - db pulls `postgres:15` (42) and llm pulls `ollama/ollama` (137).
  - api, bootstrap and trainer build from the same Dockerfile with context `.` and no `image:` or build args. UNVERIFIED (Compose v2 naming): they would be tagged `speakql-backend-api`, `-bootstrap` and `-trainer`. These are the same tags as step 2's, so a build from the worktree would retag step 2's images.
- **Not set anywhere:** container_name, networks (so the default `<project>_default` network is used), deploy, gpus. The llm container therefore runs on CPU only.
- **Dependencies and restarts:**
  - depends_on: db must be healthy for api (75-77), bootstrap (100-102) and trainer (131-133). Nothing depends on api.
  - restart: unless-stopped for db, api and llm; on-failure for trainer (134).
- **Dockerfile:** the HEALTHCHECK curls `http://localhost:8000/health` (42-43). It must move to /api/health, or the api container will report unhealthy.
- **Implications (UNVERIFIED; inferred from the facts above):**
  - With the same project name, `up`, `down`, `exec` (make test) and `logs` from the worktree act on step 2's containers.
  - **`down -v` (make clean) would delete step 2's pgdata volume.**
  - A config difference such as POSTGRES_PASSWORD would recreate step 2's db while step-2 processes are using it (Makefile:42: the data step needs the stack bootstrapped).
  - A separate project needs:
    - its own name;
    - different DB_PORT and API_PORT;
    - its own `.env`;
    - its own bootstrap, into its own fresh volume;
    - either a second Ollama, which means a new volume and a ~3 GB pull, or `COMPOSE_LLM_ENDPOINT=http://host.docker.internal:11434` to reuse step 2's Ollama (compose comment at 33-38);
    - `demo.py --base http://localhost:<API_PORT>`, plus `--code` or COMPOSE_PROJECT_NAME. Otherwise `code_from_logs` reads step 2's api logs, where it can pick up a stale code, and every wrong code counts toward the 5-failure lockout (§3.5).

Line endings: .gitattributes forces LF for *.sh, Dockerfile, Makefile, *.yml, *.sql and *.py, and `file` confirms bootstrap.sh is LF.

---

# Added 23 November 2026: step 3 acceptance requirements and issues carried forward from step 2

Recorded at Garv's request after he reviewed the step 2 evaluation. Run 3 goes forward to step 3 under the rule agreed before the results were seen: on the 265 test questions common to both test splits, API path, run 3 answered 159 (60.0%) and run 2 answered 123 (46.4%). Nothing in this section changes code, thresholds or training; every item that would change behaviour waits for Garv's decision.

Evidence for the numbers below: `C:\Users\Garv\SpeakQL-backups\step2-evaluation-2026-11-23\` (per-question results of runs 1-3 in both input modes, the E1 result files, and `SHA256SUMS`). A question's id is its line number in `Backend/ml/data/synth/test.jsonl` (271 lines, sha256 `0310c5dcedd7...`).

## A. Acceptance requirement: the generated SQL stays on the server

Sources: CLAUDE.md rule 4; §10.6 ("The generated SQL is never sent to the frontend, in either persona; it is kept in `query_log` (`generated_sql`)"); §12.1 (`generated_sql`: "Kept even when rejected"); coding-steps step 3, items 2 and 7.

Baseline: the step 2 API (Revision 5) still returns the SQL in its `/api/ask` responses (seen in E4, 23 November).

Step 3 is not accepted until all four hold:

1. No response from any route under `/api/`, and no event of the `POST /api/ask` stream (stage, answer, clarification, blocked, refusal, error, done), contains the generated SQL, for anyone, in either persona. A `blocked` event carries `rule`, `layer` and `statement_kind`, never the statement.
2. The SQL is still written to `query_log.generated_sql` on every path that produced one, blocked questions included.
3. Automated test: a generator stub returns a known statement. The test asks through every route that can carry an answer, asserts that the statement appears in no response body and no stream event, and, as a positive control, asserts that `query_log.generated_sql` holds it.
4. Real payloads: from the running step 3 API, capture the raw `POST /api/ask` stream with curl for a normal answer, a blocked question and a refusal. For each, read the statement `query_log` recorded and confirm it appears nowhere in the capture. Keep the captures, outside git, with the step 3 report.

## B. Issues carried forward

Run 3, all 271 test questions, API path, unless stated.

1. **The Gemma route never triggers.**
   - Every run 3 answer has a confidence of at least 0.729 (lowest: line 245). Its 107 wrong answers have a median of 0.979, its right ones 0.999. Run 2's lowest is 0.660.
   - So neither today's single threshold (`CONFIDENCE_THRESHOLD=0.55`, `app/config.py`) nor the §5.2 bands (`CONFIDENCE_LOW=0.47`, `CONFIDENCE_HIGH=0.63`, step 5) would send any of these questions to Gemma or ask back.
   - Run 3 is confident and wrong on all five `margin_by_category` questions (0.960-0.996, lines 191-195). That is the kind of question §11.4 uses for its low-confidence demo case, and §11.4 says to re-check that question on the final models and reword it if CodeT5 is confident.
   - For step 3's Done-when: the low-confidence answer may not be showable with run 3, although it is trained. If no real question produces it, report that; never fake it (rule 6).
   - The two bands arrive in step 5, and §5.2's threshold sweep (step 8) then sets their centre. Neither changes without Garv.
2. **Held-out question types are weak.**
   - Question types held out of training ("new shape"): 14 of 61 right (23.0%), against 150 of 210 (71.4%) for new wordings of trained types.
   - Zero on five types: `category_revenue_in_period` 0/12, `units_from_warehouse_in_period` 0/12, `margin_by_category` 0/5, `carrier_with_most_missing` 0/4, `average_order_by_month` 0/4.
   - The figure to report is step 8's, on the hand-written held-out set (§14.1, 50+ pairs).
3. **Counting versus summing.**
   - 17 of run 3's 107 wrong answers use COUNT where the gold statement uses only SUM, or the reverse: lines 77, 121, 146, 162-164, 175-177, 193, 195, 209, 211, 224, 227, 236, 237.
   - Four of them were right in run 2, so they are regressions: 121 ("What did ... sell", a total answered with a count), 146 (a count answered with an invented sum), 236 and 237 ("...'s orders during ...", a count answered with a total).
   - Other regressions, probably interference from the counting types added in step 2: 102-104 ("our N largest supplier orders" answered as suppliers ranked by number of orders) and 270 (one of the new counting types; `LIMIT 1` dropped).
   - Any training change waits for Garv.
4. **End-to-end latency.**
   - In E4 the API reported a `latency_ms` of 2-17 ms, because it times execution only (`result.elapsed_ms` in `api/routes_ask.py`). Gemma's explanation took about 6.5 s per answer, and 25.4 s on the first call, with Gemma on CPU in Docker.
   - §10.6 requires `done.latency_ms` on every path, and the frontend shows it (FE A3), so it must time the whole answer, explanation included.
   - §5.5's figures (about 2 s for a local answer) are expected values for the GPU laptop. Quote only re-measured figures (rule 7).
5. **"The week of 16 March 2025" (lines 48 and 213).**
   - The resolver leaves a full date as typed, on purpose (`core/dates.py` docstring), so these two questions get no added range. The gold counts the seven days from 16 March (`>= '2025-03-16' AND < '2025-03-23'`).
   - All three runs are wrong. Run 3 writes an empty range (`>= '2025-03-16' AND < '2025-03-16'`), which runs and returns a count of zero or an empty total, at confidence 0.967 and 0.963.
   - Decision for Garv: keep it as a stated limitation, or teach the resolver "the week of <date>". The second also changes the training data, because `ml/synth.py` uses the same resolver, so it would need another retrain.
