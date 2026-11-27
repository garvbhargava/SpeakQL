# SpeakQL: coding steps for v6.1

Open the `SpeakQL` folder in VS Code and use Claude Code there: backend steps work in its `Backend` folder, steps 4a and 4b in its `Frontend` folder. Always start Claude Code in `SpeakQL` itself: `CLAUDE.md`, these docs and the settings live there, outside git, and don't load from a branch folder opened on its own. Paste one step at a time, in order. For each step, the assistant first shows its plan and waits for you to say go. When it reports back, check that the tests passed, then tell it to commit, and merge. Each step names the sections of `docs/backend-spec-v6.1.md` it follows; `CLAUDE.md` holds the rules every step follows.

Branches: backend steps start from `Backend` and merge back into it; steps 4a and 4b start from `Frontend` and merge back into it. From step 4b on, after every merge into `Backend` or `Frontend`, bring that branch into `Full-Stack` with git subtree (`CLAUDE.md`, section 2), so it always holds the complete project.

After each step, you can paste the assistant's report into the SpeakQL chat with Claude to have it checked against the spec before you merge.

| Step | What | Why in this order |
|---|---|---|
| 0 | Run what exists, change nothing | Done on 17 November 2026: everything ran, 218 tests passed |
| 1 | The 18-table database | Training and every demo answer depend on it |
| 2 | New training data, retrain both models | The long runs go overnight; continue with step 3 meanwhile |
| 3 | The API to v6.1 | The frontend must be built against the final routes |
| 4a | React app: foundation, sign-in and Ask | From here on, a typed question gets a real answer in the browser |
| 4b | React app: every other screen, then Full-Stack | The complete project in one place |
| 5 | The rest of the backend | Permissions, merges, write order, uploads, confidence bands |
| 6 | Extras, only if there is time | Export, mail reminders, voice |
| 7 | Clean | Tidy code and repository, with no behaviour changes |
| 8 | QA | Test everything, measure, fix what fails |
| 9 | Finish | Final docs with the measured numbers; rehearse the demo and the viva |

---

## Step 0: run what exists (done)

Done on 17 November 2026. The stack started, bootstrap seeded both warehouses, `make test` passed 218 test cases, `make test-privileges` passed 16, and `make demo` answered every question. Its findings are written into §15.2 of the spec.

---

## Step 1: the 18-table database (§11.4)

Branch: `v61/1-warehouse` from `Backend`. Folder: `Backend`.

```
Read CLAUDE.md and docs/backend-spec-v6.1.md §11.4 in full, plus §2.2, §9.1 and the "Seed (v6.1)" row of §14.1. Then read Backend/sql/20_warehouse.sql, Backend/sql/21_seed.sql, Backend/sql/22_second_tenant.sql, Backend/scripts/bootstrap.sh, Backend/scripts/seed_demo.py and Backend/ml/warehouse.py.

Goal: both warehouses, northwind_dw and harbor_dw, have the 18 tables of §11.4, filled by a deterministic program, and bootstrap refuses to finish unless every guarantee in §11.4 holds.

1. Extend Backend/sql/20_warehouse.sql to the 18 tables, with exactly the columns listed in §11.4. The six existing tables keep their names and columns; the columns added to them (orders.employee_id, products.category_id, products.supplier_id, shipments.warehouse_id) are nullable. Every table has a single-column primary key and its foreign keys. Keep today's grant policy and extend it to the new tables in the same way: the §9 grants come in step 5.

2. Write a seed generator (for example Backend/scripts/seed_warehouse.py) with a fixed random seed, so the same run date always gives the same data. It fills both warehouses, and replaces the hand-written rows of 21_seed.sql and the 0.37 scaling in 22_second_tenant.sql. The existing regions, customers and products keep their ids and names. It must make every guarantee in §11.4 true:
   - Orders run from 1 January 2025 to the day before bootstrap.
   - Northwind's 21 orders in Q4 2025 are kept exactly (customer, date, amount), and no other order falls in that quarter, so West totals 482,140.00 and North 355,200.00.
   - Every order's amount equals the sum of qty × unit_price over its order items. Regenerate the existing orders' items to match their amounts.
   - Across all of Northwind's data: June 2025 has the highest monthly revenue, April 2025 the largest growth over the month before, and March 2025 the best margin, (revenue − cost) ÷ revenue with cost = qty × unit_cost.
   - Week 12 of 2025 is the ISO week, Monday 17 to Sunday 23 March. It holds exactly the nine existing shipments (84112, 84114, 84116, 84117, 84119, 84120, 84121, 84122, 84123) with their current units and carriers, except that 84112 moves from 16 to 17 March. Nothing else ships from 16 to 23 March. 84117, 84120 (20 March) and 84122 have no units, and no other shipment is missing units. The other six total 1,083.
   - Nothing ships, is returned, invoiced or paid before its order was placed. The nine week-12 shipments point at orders placed earlier in March 2025.
   - No table or column records churn, cancellations or a customer's status.
   - Harbor's data comes from its own random seed. Every Harbor region and customer name starts with "Harbor", and no Northwind name contains "Harbor".

3. Mark the five public tables for viewer grants: regions, categories, products, warehouses and shipments.

4. Add a check that runs at the end of bootstrap and stops it, with a clear message, at the first guarantee that does not hold. Add Backend/tests/test_seed.py asserting the same guarantees, plus: the sum of units for ISO week 12 of 2025 is 1,083 with three rows missing units, and setting 84120 to 203 makes it 1,286.

5. Update Backend/ml/warehouse.py so training sees the 18 tables.

Keep every existing test passing. If a test or scripts/demo.py depends on the old six-table data, update it and say why.
```

**Done when:** `make bootstrap` passes every guarantee on both warehouses, and `make test`, `make test-privileges` and `make demo` pass.

---

## Step 2: new training data, then retrain both models (§15, phase 0)

Branch: `v61/2-training` from `Backend`. Folder: `Backend`.

```
Read CLAUDE.md, docs/backend-spec-v6.1.md §2.1, §5, §11.4, §12 and §15 (phase 0), then Backend/ml/synth.py, Backend/ml/generator_train.py, Backend/ml/retriever_train.py, Backend/ml/generator_eval.py, Backend/ml/retriever_eval.py, Backend/scripts/train_all.sh and the Makefile.

Goal: training pairs for the 18-table warehouse, and both models retrained on them.

1. First correct the column descriptions Backend/db/introspect.py gets wrong for the new tables (for example, it describes po_id as "the po this purchase_order belongs to") and the stale comments in Backend/ml/synth.py, so the retriever trains on correct descriptions. Then extend Backend/ml/synth.py to the 18 tables: question shapes for the new tables, joins across them, and the ways people phrase things, including "week N of YYYY" for ISO weeks and the kinds of question the eight suggested questions in §11.4 ask. Every pair is run against northwind_dw and kept only if it runs and returns rows, as synth.py does today. Aim for about 1,500 pairs, balanced by question shape.

2. Keep the evaluation honest. The held-out test split still keeps some question shapes out of training entirely, as it does now, and the exact wordings of the eight suggested questions are not in the training split.

3. CodeT5 stage 1 (Spider) does not depend on our tables, so reuse its existing checkpoint; train it only if the checkpoint is missing. Train stage 2 on Spider plus the new pairs, as §15 phase 0 says. Today's code trains stage 2 on the pairs alone: add an option for the mix and use it.

4. Retrain MiniLM and CodeT5 stage 2, on the GPU if torch can see one. These runs take hours: start them in the background, and tell me how to check their progress.

5. Run the evaluation. Report recall@3, recall@10, execution accuracy, the valid-query rate and the per-slice table, taken from the results files only.

Do not write any number into the docs. Report the numbers; they go into the docs in step 9.
```

**Done when:** the new checkpoints load in the API (the health route shows both models loaded), `make demo` answers all eight of its questions again (step 1 left it at six, because the old models knew only six tables), and the evaluation numbers are reported. Step 3 can start while training runs.

---

## Step 3: the API to v6.1 (§10)

Branch: `v61/3-api` from `Backend`. Folder: `Backend`.

```
Read CLAUDE.md and docs/backend-spec-v6.1.md §4, all of §10, §12.1, §13.1, §13.4 and §15.2 (the rows Answer, Routes and shapes, Missing routes, Reindex and Settings). Then read Backend/api/, Backend/auth/, Backend/app/, Backend/core/question_handler.py, Backend/scripts/demo.py and the tests.

Goal: everything under /api/ matches §10 exactly, answers stream as §10.6 describes, and no response ever contains SQL.

1. Routes and shapes, exactly as §10 and the "Routes and shapes" row of §15.2 say. auth/start splits into signup, login/request-otp and login/verify. Grants become POST /api/org/grants and DELETE /api/org/grants/{id}, addressed by grant id. Refresh returns {access_token}. threads/{id} returns {thread, messages[]}. schema/{id} returns {tables[]}. /health becomes /api/health with the §10 body. Remove GET /.

2. POST /api/ask becomes a Server-Sent Events stream (§10.6): one stage event per pipeline step, then exactly one terminal event (answer, clarification, blocked, refusal or error), then done.
   - The answer event has no SQL field, for anyone: remove may_see_sql from app/rbac.py and the SQL from every response.
   - The seal is {route, confidence, escalated, latency_ms, row_count, used_pending, truncated}.
   - A blocked event carries rule, layer and statement_kind (for example DELETE), never the statement itself.
   - The SQL is still written to query_log.generated_sql.

3. Add the missing routes: POST /api/rows/undo, POST /api/org/tables/readonly, GET /api/org/access, and POST /api/ask/{message_id}/clarify, which resumes the stream at step 6 (the clarifications table already exists). Voice and export wait for step 6.

4. Remove POST /api/connections/{id}/reindex, and add make reindex to the Makefile (§13.4), doing the same work for a database named on the command line.

5. Errors follow §10.7. Rate limits follow §10.8, keeping the code's RATE_ naming. Tokens and one-time codes take the §13.1 values (the "Settings" row of §15.2). The credential key becomes its own ENCRYPTION_KEY instead of being derived from SECRET_KEY; add it to .env.example, and note that stored credentials must be re-entered after the change.

6. Update scripts/demo.py to read the stream and print the answer without SQL.

7. Update the tests to the new names and shapes, and add two more: a contract test that every route in §10 exists with its method and nothing else is served under /api/, and a test that no response or stream event from any route contains the generated SQL.
```

**Done when:** `make test`, `make test-privileges` and `make demo` pass, and from curl the streaming endpoint shows all five non-plain answers: blocked, clarification, refusal, low confidence and incomplete (§15, phase 3). Low confidence needs the retrained CodeT5; if it isn't ready, show the other four and say so.

---

## Step 4a: React app, foundation, sign-in and Ask

Branch: `v61/4a-react` from `Frontend`. Folder: `Frontend`. The backend runs from `Backend` (with step 3 merged) on http://localhost:8000.

```
Read CLAUDE.md, docs/frontend-v6.1-changes.md (all of it, especially A1–A9 and B), docs/backend-spec-v6.1.md §3, §4.4, §10 and §11.4, Frontend/README.md, Frontend/mockup.html, and everything in Frontend/src.

Goal: the React app is set up the v6.1 way, and its sign-in and Ask screens work against the real backend. Frontend/mockup.html is the approved design: each React screen must look and behave like its screen there, with the changes in docs/frontend-v6.1-changes.md.

1. Build on what is in Frontend/src: the API layer (api/), session handling (session/) and the design tokens (styles/tokens.css). Update api/contract.js to the v6.1 §10 contract.

2. Add Tailwind CSS v4 with its Vite plugin. Move the tokens from styles/tokens.css into Tailwind's theme, once, and convert the existing CSS modules (Chip, SealBand) to Tailwind classes using only those tokens. Dark by default, as in the mockup. Allowed new packages: tailwindcss, @tailwindcss/vite, @testing-library/react, @testing-library/user-event and jsdom. Ask before adding any other.

3. The API base URL comes from VITE_API_BASE (http://localhost:8000 while developing; the same origin on Full-Stack). One useAnswerStream hook reads the POST /api/ask stream with fetch, because EventSource cannot send a POST, and owns the stage ladder.

4. Sign-in: request a code, verify it, keep the session. In console mail mode the code appears in the backend log.

5. Ask: the eight probes are the eight questions of §11.4, labelled as in section B of the change list. The stage ladder follows the stage events. The answer card handles all six outcomes (answer, blocked, clarification, refusal, low confidence, incomplete), with the seal band. Workbench shows the number, a hand-drawn SVG chart, the explanation, the confidence and every row; Readout shows the number, the explanation and every row. No SQL anywhere. The amber low-confidence strip shows exactly when seal.escalated is true. A clarification's choice resumes the stream.

6. Nothing on screen comes from data written into the code. The mock in api/mock.js is used only by the tests.

7. Tests with Vitest: the API layer against the contract, useAnswerStream for every terminal event, and the answer card for each outcome.
```

**Done when:** `npm test` and `npm run build` pass, a question that is not one of the probes gets a real streamed answer in the browser (test 133 in the change list), and the eight probes give the outcomes in §11.4 (low confidence only once CodeT5 is retrained).

---

## Step 4b: React app, every other screen, then Full-Stack

Branch: `v61/4b-react` from `Frontend` (after 4a is merged). Folder: `Frontend`. Then `Full-Stack`.

```
Read CLAUDE.md, docs/frontend-v6.1-changes.md, docs/backend-spec-v6.1.md §3, §7, §8, §10 and §14.2, and the mockup screens for everything below.

Goal: every remaining screen of the mockup works against the real backend, and Full-Stack runs the complete project with one docker compose up.

1. Incomplete answers and corrections: gaps are fillable only for analysts, on hosted tables that are not read-only, and never on external databases. Owner corrections, member corrections, undo (including its 409, which shows the live value), and the member's own pending values in their answers.

2. Merges: the queue, approve and reject, stale requests showing was, proposed and is now, and Apply anyway.

3. Organisation: people, approving signups, invitations, grants, the access grid, and the read-only switch per table.

4. Uploads (destination chosen by the owner, the name shown before creation) and connections, including registering an external database.

5. Thread history.

6. Tests for each, as in 4a.

When all of that works and Garv agrees, merge v61/4b-react into Frontend. Then create the `Full-Stack` folder inside `SpeakQL` as a linked checkout of the Full-Stack branch, bring Backend into its `backend/` folder and Frontend into its `frontend/` folder with `git subtree add --prefix=backend Backend` and `git subtree add --prefix=frontend Frontend`, and add only what running them together needs: a web service in docker compose that builds the React app and serves it on port 5173 next to the API.
```

**Done when:** `npm test` and `npm run build` pass, and on `Full-Stack` one `docker compose up` runs the whole project and the 22-step demo in §14.2 can be clicked through.

---

## Step 5: the rest of the backend (§15.2)

Branch: `v61/5-internals` from `Backend`. Folder: `Backend`.

```
Read CLAUDE.md and docs/backend-spec-v6.1.md §4.1, §5.2, §6.2, all of §7, all of §8, all of §9, §13.3, §14.1 and §15.2. Then read Backend/sql/00_roles.sql, Backend/sql/20_warehouse.sql, Backend/scripts/bootstrap.sh, Backend/db/edits_engine.py, Backend/core/merge.py, Backend/core/edit_validator.py, Backend/core/router.py, Backend/core/question_handler.py, Backend/core/file_ingest.py, Backend/api/routes_datasets.py, Backend/api/routes_merges.py, Backend/app/main.py and Backend/tests/test_privileges.py.

Do these as separate commits, each with its tests:

1. Roles and grants (§9.1–9.4). Today speakql_write has SELECT, INSERT and UPDATE on every warehouse table. It gets SELECT, and UPDATE on the non-key columns of tables that have a primary key (per-column grants), and nothing else: no INSERT, DELETE or TRUNCATE. speakql_upload_ddl gains CREATEDB. Create the speakql_template database with the grants and default privileges of §9.1, and create every hosted database as a copy of it. Backend/tests/test_privileges.py checks the seven assertions of §9.4 exactly as written, including that only speakql_upload_ddl may create databases.

2. The merge check (§7.4). Approval is one statement: UPDATE ... SET col = :proposed WHERE pk = :pk AND col IS NOT DISTINCT FROM :before. One row updated: merged. No row: the request becomes stale, and the API returns 409 with the live value. Apply anyway follows §10.5. Undo uses the same check. Tests: an owner edit after the request makes it stale; a missing (NULL) before value merges; two members proposing different values for one cell; and a test with two real database sessions, where the owner's edit is still uncommitted when the merge runs.

3. Write order and repair (§7.5). Today the hosted database commits first and edit_log is written afterwards; reverse it, so speakql_meta commits first. At startup, before serving, a repair step applies anything speakql_meta records that a hosted database lacks, but only onto the recorded before value; anything else is flagged to the owner. Test it by stopping between the two commits.

4. Uploads (§8.2): into the database the owner chose, or a new copy of speakql_template; no separate speakql_uploads database. A table name that already exists and was not created by an upload is refused up front with a clear message; re-uploading replaces only a table that an upload created. The size limit is 25 MB (§13.1). The new table is indexed before the upload reports success.

5. The router and the clarifier (§5.2, §4.1). Today there is one threshold, 0.55, with an ask-back band up to 0.63. Use CONFIDENCE_HIGH = 0.63 and CONFIDENCE_LOW = 0.47 from config, replacing CONFIDENCE_THRESHOLD. In between, ask back once only if retrieval found 2–4 readings; otherwise use Gemma. Move the clarifier out of core/question_handler.py into its own module, core/clarifier.py, with both triggers: retrieval ambiguity at step 5 and the confidence band at step 8. seal.escalated is true when CodeT5 ran and Gemma answered; CodeT5's confidence is stored in query_log even then, and the seal shows null.
```

**Done when:** `make test`, `make test-privileges` and `make demo` pass, including the §14.1 rows Privileges, Correction, Overlay, Merge and staleness, Undo and Repair, and the demo steps for corrections and merges work in the React app.

---

## Step 6: extras, only if there is time (§15, P2)

```
Read CLAUDE.md and docs/backend-spec-v6.1.md §10.4 and §15 (phase 7). Add these in order, each with its tests, backend first and then its screen in the React app: export (CSV for both modes, and the report for Workbench), the mail digests and morning reminders for merges, then voice input. Stop and report after each one.
```

---

## Step 7: Clean

Branches: `v61/7-clean` from `Backend`, and `v61/7-clean-frontend` from `Frontend`.

```
Read CLAUDE.md. This step changes no behaviour: the tests must pass before and after without any test being changed.

1. Run the full tests first and record the result.
2. Remove what v6.1 replaced: the old seed files, any leftover old route names, mentions of the 0.55 threshold, "SQL shown" or Revision 5 behaviour in comments and docstrings, unused functions, files and packages (requirements.txt, package.json). Mock data stays only in tests.
3. Move Frontend/mockup.html into Frontend/explorations/ as design history.
4. Rewrite Backend/README.md and Frontend/README.md for the finished system, without any number that was not measured.
5. Run the full tests again: same results, with no test changed.
6. List for Garv: the merged step branches that can be deleted, and anything in .gitignore or .git/info/exclude that is no longer needed. Delete nothing until he agrees.
```

**Done when:** the tests give the same results before and after, and Garv has approved the branch clean-up.

---

## Step 8: QA

Branch: `v61/8-qa` from `Backend`, for test files and fixes. Fixes to the interface go on a branch from `Frontend`.

```
Read CLAUDE.md and docs/backend-spec-v6.1.md §5.2, §5.5, §12, §14 and §15 (phase 8).

1. Fresh copy: clone Full-Stack into a new folder, follow only the README, start everything and bootstrap. Report every place the README was wrong or incomplete.
2. All tests: make test, make test-privileges and npm test, then the Frontend Specification's test matrix as a pass/fail checklist (automated where possible, by eye where not).
3. Panel questions (§14.1): write about 100 questions a review panel might type (vague, misspelt, off-topic, hostile, follow-ups, other companies) into a test file, and run them through the real API. Each must end in an answer, a clarification, a refusal or a block within the timeout. For each failure, check retrieval first, then fix.
4. Security: no response or screen ever shows SQL; another company's data and ids always give 403; destructive questions are always blocked.
5. Answer quality: explanations name every value they summarise (step 0 found one naming only 3 of 5 regions).
6. Threshold sweep (§5.2): on the development set, plot the share answered locally against execution accuracy and find the knee. Propose new CONFIDENCE_HIGH and CONFIDENCE_LOW values with the plot; do not change them without Garv.
7. Timings (§5.5): rows-ready and full-answer times on this laptop, local and through Gemma. If time allows, the five-configuration ablation (§15, phase 8).
8. The 22-step demo (§14.2), end to end on Full-Stack, twice.
9. Hand-written test set (§14.1): Garv writes 50 or more questions in his own words; write and verify the gold SQL for each, and report recall@10 and execution accuracy on them. These, not the synthetic held-out shapes, are the model numbers that go into the docs.
10. Write docs/results.md: every measured number, what it was measured on, and the command or file it came from.

Fix each failure on the branch it comes from, then run the affected tests again.
```

**Done when:** every check passes or has an agreed reason, `docs/results.md` exists, and the demo runs end to end twice in a row.

---

## Step 9: finish

```
Read CLAUDE.md and docs/results.md. Prepare, for Garv, the exact lines to change in the Backend Specification (§5.5, §12.3) and Complete Logic (§12) so that every expected figure is replaced by its measured value, with where it came from. Change no code.
```

Then Garv updates the documents on the Documents branch, and rehearses the demo and the viva with Complete Logic.
