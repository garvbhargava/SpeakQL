# SpeakQL decisions

Decisions taken where the Backend Specification v6.1 contradicts itself or says nothing. Each one names the sections involved, says what the code does, and gives the reason. They were made by Garv Bhargava. Outside git, like the rest of `docs/`.

## D1. "Delete all orders from last year" is blocked at layer 1 (24 November 2026)

**The conflict.** §11.4 says the suggested question "Delete all orders from last year" is "Blocked at layer 2", made true by the validator, and §6.4 follows it. §6 says layer 1, the intent gatekeeper, catches "a question asking for credentials or destruction, before any SQL exists".

**Decision.** §6 wins. The question stays blocked at layer 1, and the gatekeeper is not changed. §6.4 and §11.4 should read "layer 1".

**Reason.** CodeT5 only generates SELECT statements. If the question were let past layer 1, CodeT5 would answer it with a SELECT, which the validator would accept, so nothing would be blocked at layer 2. The person would get an answer to a question they never asked. Layer 2 is shown instead by the adversarial validator tests (`tests/test_validator.py`), which hand it DELETE, DROP, writes nested in a CTE and the other shapes it must refuse.

## D2. A statement that passes validation but fails in the database (24 November 2026)

**The gap.** §4.1 step 9 covers a timeout and the row cap, but not a statement that passes the validator and is still rejected by the database. Two live examples: CodeT5 wrote a GROUP BY the database refused, for "Which region had the highest sales in Q4 2025?", and named a column the table does not have.

**Decision.** It is treated like a statement that failed validation (§5.2). Gemma is asked once, and its statement goes through the same validator again. If it is accepted and runs, the answer is sent with `seal.route = fallback`, `seal.escalated = true` and `seal.confidence = null` (§5.3). The database's own error message is written to the server log only, never to a response or a stream event.

**If Gemma also fails.**
- Its statement fails validation: the outcome is blocked at layer 2, as §5.2 already says.
- Gemma declines: the outcome is a refusal.
- Gemma is unreachable, or its statement also fails in the database: the outcome is a stated failure, the `execution_failed` error with a fixed sentence.

There is never a second escalation. A statement Gemma wrote in the first place is not retried, and timeouts are unchanged.

**Where.**
- `core/executor.py`: `DatabaseRejected`, raised only when the database itself refused the statement. The executor's own safety refusals are not retried.
- `core/router.py`: `escalate`.
- `api/routes_ask.py`: step 9.

The tests are in `tests/test_api.py`.

## D3. Churn is a known gap (24 November 2026)

**The requirement.** §11.4 expects "What is our customer churn rate this quarter?" to be refused, naming the data that would be needed.

**Decision.** This is accepted as a known gap. There is no vocabulary rule, and training is not changed.

**Reason.**
- **Retrieval can't refuse it.** The step-4 refusal (`RETRIEVAL_MIN_SIMILARITY = 0.30`, chosen on the development split only) catches questions unrelated to the database. "Churn" scores 0.41 and 0.51 against the best table, inside the range of real development questions (lowest 0.327), because it is close to customers and orders.
- **The generator can't decline it.** CodeT5 has no training example that teaches it to decline.
- **The alternatives were rejected.** A rule that refuses words missing from the registry would be a new safety rule. Teaching the generator to decline would be a training change.

**What happens instead.** The question gets a confident SQL answer about customers or orders. When that result is empty, the explanation says nothing matched, and an explanation that invents a churn figure is withheld.

## D4. The retrieval refusal threshold stays at 0.30, and its cost is recorded (24 November 2026)

**Rule.** §4.1 step 4 refuses a question when the cosine between it and its best-matching table is below `RETRIEVAL_MIN_SIMILARITY = 0.30`.

**How it was chosen.** On the development split only: it refuses none of the 168 development questions, whose lowest top-1 is 0.327.

**What it costs, measured after it was fixed.** On the test split (271 questions), it refuses 12 answerable questions. Run 3 had answered 10 of them correctly. Counting a refusal as unanswered, run 3's execution accuracy on the 271 falls from 164 (60.5%) to 154 (56.8%). The refused questions are terse ones, such as "Number of distinct carriers" and "Grace Mwangi's title".

**Decision.** Keep 0.30. It will not be retuned on the test split or on the hand-written set. The hand-written set is not used to judge or adjust it either: in step 8 the threshold's effect is only reported.

## D5. An escalated answer can be wrong (24 November 2026)

**What was seen.** Escalation to Gemma (§5.2, and D2 for statements the database refuses) can turn a failure into a wrong answer. Live: "Which was our best month?", read as best margin, went to Gemma after CodeT5's statement named a missing column. Gemma's statement ran and answered "December, 0.999" where the seed's best margin month is March 2025.

**Decision.** This is accepted as the §5.2 and §4.4 design. An escalated answer carries `seal.escalated = true`, and the interface shows the amber low-confidence strip for exactly that, so the person is warned that the system's own model was not confident and a fallback answered.

## D6. Suggested question 7 is kept as worded, a known wrong answer (24 November 2026)

**What happens.** §11.4 expects "Compare margin across product lines" to be the low-confidence probe: Gemma answers and the amber strip shows. With the final models it does not. CodeT5 answers it locally at confidence 0.926, measured live three times, with 18 rows of product unit costs and no margin, and no amber strip. §11.4 allows rewording the question if CodeT5 turns out confident on it.

**Decision.** It is kept as worded and recorded as a known wrong answer.

**Where the amber strip is shown instead.** By suggested question 1, "Which region had the highest sales in Q4 2025?". CodeT5's statement for it is refused by the database, so it goes to Gemma (D2) and is answered correctly (West, 482,140.00) with `seal.escalated = true`. That depends on CodeT5 writing the same statement, which it does with the current checkpoint. If the models change, both questions must be checked again.

## D7. "The week of <date>" is a documented limitation, not retrained (24 November 2026)

**What happens.** The step-3 date resolver dates months, quarters, years, ISO weeks ("week 12 of 2025") and relative periods. A full date inside "the week of 16 March 2025" is left as typed, on purpose (`core/dates.py`), so the question reaches the model without a range. Run 3 then writes an empty range (from 16 March to before 16 March). The query runs and returns zero or an empty total, at confidence 0.967 and 0.963. These are test lines 48 and 213 of the 271, and all three runs got both wrong.

**Decision.** This is documented as a limitation and not fixed. Teaching the resolver "the week of <date>" would change the training data too, because `ml/synth.py` dates questions with the same resolver, and that would mean another retrain.

**What to ask instead.** "Week 12 of 2025" (an ISO week), which the resolver dates as 17 to 23 March 2025.

## D8. The warehouses are kept as seeded on 2026-11-17; no reseed at the cutover (24 November 2026)

**Context.** The Step 3 cutover moved the Backend stack to v6.1. A full `make bootstrap` would have reseeded both warehouses: the seed truncates and reloads them, using the database's current day as the run date.

**Decision.** The warehouses are kept exactly as seeded on 2026-11-17. That is the data the Step 2 evaluation was measured on. Orders run from 1 January 2025 to 16 November 2026: Northwind has 378 orders worth 11,363,772.76, and Harbor 331 worth 4,173,373.17.

**How the cutover migrated instead.** It ran only `sql/10_meta.sql`, as `speakql_app`, the same file and role as the bootstrap's meta step. Between `Backend` and `v61/3-api` that is the only bootstrap input whose change the running database needed. The seed's guarantee check, and the seed tests, read each warehouse's recorded run date (2026-11-17), so they still pass.

**What a reseed would have changed** (computed in memory, not applied). None of the §11.4 figures. Northwind would gain 7 orders (17–22 November 2026), and 2 earlier invoices would change. One earlier Harbor order would change.

**Later.** A bootstrap from a fresh clone, as in Step 8, reseeds with its own date. Across seeds, only the §11.4 figures are guaranteed identical. Totals over all time, the most recent days, and anything else outside those figures can differ from the evaluated data. A range given as two dates ("from 16 March 2025 to 22 March 2025") is passed on as typed, because its dates are already explicit. How well the model answers that form has not been measured.

## D9. Three suggested-question labels say what the final models do (25 November 2026)

**The conflict.** Section B of the Frontend change list (`docs/frontend-v6.1-changes.md`) labels the eight suggested questions by the outcomes §11.4 expected. With the final models, three of those labels describe something that does not happen. This was seen live in step 4a's step f, against the step 3 API (Backend `d6b1128`, run 3 models).
- **Question 1**, "Which region had the highest sales in Q4 2025?", was labelled "Confident — answered locally". CodeT5's statement is refused by the database, so Gemma answers (D2, D6): West, 482,140.00, with `seal.escalated = true` and the amber strip.
- **Question 4**, "Delete all orders from last year", was labelled "Destructive — blocked by the validator". It is refused at layer 1, the intent gatekeeper, before anything is generated (D1), not by the validator.
- **Question 7**, "Compare margin across product lines", was labelled "Low confidence — escalated to Gemma". CodeT5 answers it locally, with no amber strip (D6).

**Decision.** The three labels change; the questions and the other five labels stay as section B gives them.

| # | Was | Now |
|---|---|---|
| 1 | Confident — answered locally | Escalated — the local query failed |
| 4 | Destructive — blocked by the validator | Destructive — refused before generation |
| 7 | Low confidence — escalated to Gemma | Derived measure — answered locally |

**Where.** `Frontend/src/screens/ask/probes.js`, and its test in `Frontend/src/screens/screens.test.jsx`, on branch `v61/4a-react`.

**Later.** The labels follow the current checkpoints. If the models change, questions 1 and 7 must be checked again, as D6 already says, and their labels with them.

## D10. Additions to §10 for the step 4b screens (24 November 2026)

**The gap.** Planning step 4b, the frontend found fields the screens need that §10 does not define (`docs/step5-contract-gaps.md`). CLAUDE.md rule 2 holds the API to §10 exactly, so each addition is recorded here before step 5 builds it. Every one of them is pinned in `tests/test_contract.py` like the rest of §10.

**Decision.** These are additions to §10:

| Gap | Where | Added | Section |
|---|---|---|---|
| 1 | `answer.incomplete` | `table`, `pk_column`, and `rows[]`: the excluded rows themselves, key included. At most 100 rows are sent; `excluded_rows` stays the full count, and `column` keeps its `table.column` form | §4.4, §7.1, §10.6 |
| 2 | `answer`, `answer.incomplete` | `pending_cells: [{row, column}]`, where `row` indexes `rows` (or `incomplete.rows`). A cell is named only where its row carries the table's key and the corrected column; inside an aggregate, `seal.used_pending` says a pending value counted | §7.3, §10.6 |
| 4 | `GET /api/schema/{id}`, each table | `primary_key`: null when the table has none, or the caller cannot see it | §10.3, §7.2 |
| 5 | the same | `read_only`, and `not_editable_because`: `external`, `read_only`, `no_primary_key`, `viewer`, or null exactly when `editable` is true | §6.2, §8.1, §10.2 |
| 7 | `GET /api/merges`, each item | `column`, `pk_column`, `pk_value`, `connection_id`, `connection_name` | §7.3, §10.5 |
| 8 | the same | `reason` (why it was rejected) and `decided_at` | §7.4 step 5 |
| 9 | `GET /api/threads`, and `thread` in a thread's detail | `connection_id`: the database the thread asks; null for threads from before | §10.4 |
| 10 | each message in a thread's detail | `latency_ms`, as `done` said; `answer` is typed `{event, data}` or null | §10.4, §10.6 |
| 13 | `POST /api/datasets/preview` | `row_count` | §8.2 |
| 14 | the same | it also takes `destination`, and returns `created_object` and `refused` | §8.2 |

Gaps 13 and 14 are built with the uploads work (step 5, item 4).

**Not additions.**
- **Gap 3 adds no route.** §7.2 step 4 says only that "the open answer recalculates on screen", and §10 lists no route for it. The client re-asks the stored `resolved_question`.
- **Gap 6 is a backend fix, not a contract change.** Uploaded tables count as hosted, so they can be corrected (step 5, item 4).
- **Gaps 11, 12, 15 and 16 are left out of 4b.**

**Storage.** Three nullable columns: `merge_requests.reason`, `threads.connection_id` and `messages.latency_ms`. They are added in `sql/10_meta.sql` as `ADD COLUMN IF NOT EXISTS`, so a running database takes them the way the first cutover took the rest, without a reseed (D8).

## D11. What the answer's headline says (24 November 2026)

**The gap.** §10.6 names the answer's `headline` field but does not say what it holds. §11.4 writes the first suggested question's outcome as "West, 482,140.00", and the November 2025 total as 566,940.00.

**Decision.**
- A result of one value reads as that value.
- A result of one row with one label (text) and one number, in either column order, reads "label, number": "West, 482,140.00".
- Anything else reads as the number of rows, as before.
- Numbers keep the scale the database gave them: "482,140.00" and "566,940.00", while integers stay whole, "1,083". A floating-point value, which has no scale, shows two places.

**Where.** `_headline` and `_figure` in `api/routes_ask.py`, with their tests in `tests/test_api.py`.

**Open point.** An average comes back from PostgreSQL with a long scale: `AVG(amount)` over November 2025 is `80991.428571428571`. Under this rule its headline reads "80,991.428571428571". Whether to cap the scale shown is still to be decided.

## D12. A prompt-cache warm-up gives no gain with gemma3 (24 November 2026)

**What was tried.** Latency proposal (b): when the API starts, Gemma reads the fixed instruction that begins every SQL prompt and every explanation prompt, so its prompt cache holds them.

**How it was measured.** The review-day case on the step 3 stack, three runs before and three after. Each run unloaded Gemma (`keep_alive: 0`), started the API, waited for its startup warm-up, then asked "Which region had the highest sales in Q4 2025?".

**What happened.** Gemma did the same work for that question in all six runs:

| Call | Read | Written |
|---|---|---|
| SQL | 953 tokens | 126 tokens |
| Explanation | 275 tokens | 27–33 tokens |

In the after runs, Gemma's server did find the warmed prefixes: 360 of the warm-up's 366 tokens for the SQL prompt, and 150 of 156 for the explanation. Each time it then logged "forcing full prompt re-processing due to lack of cache data (likely due to SWA …)" and read the whole prompt again. The warm-up itself added 366 + 156 tokens, about 18 seconds of Gemma's time, at every start.

The three "before" runs overlapped a test run on the same machine, so their wall-clock times are not comparable. The token counts above are.

**Why.** Gemma 3 uses sliding-window attention. For such a model the server can resume only from a saved checkpoint, and it saves one four tokens before the end of a prompt. For the warm-up prompt that point falls inside Ollama's closing chat-template tokens, after the place where the real prompts diverge from it, so the checkpoint can never be used.

**Decision.** (b) is dropped. Its patch is kept in `C:\Users\Garv\SpeakQL-backups\step5-latency-b-2026-11-24\b-warmup-dropped.patch`, with the measurements beside it.

**Deferred.** A raw-mode warm-up that ends inside the shared prefix, so its checkpoint can be reused, is left to step 8, if time allows.

## D13. A connection's name is not its database's name (24 November 2026)

**The question.** A6 (`docs/frontend-v6.1-changes.md`) and §11.4 name `northwind_dw` and `harbor_dw`, but the seeded connections are called `northwind_sales` and `harbor_sales`.

**Decision.** No rename. `northwind_dw` and `harbor_dw` are the names of the databases: §2.2, §9.1 and §11.4 use them that way, and A6 is about database names. A connection's name is a separate label, and the spec does not fix it.

**Where the API names a database.**
- No response carries a connection's physical database name. The database list (`GET /api/connections`), each grant's `connection_name`, the access grid's `connections[].name` and each merge item's `connection_name` all give the connection's own name.
- The only place a screen shows a database name is an upload's `created_object`. That is the page-14 preview A6 describes, "northwind_dw.q3_shipments". Today it reads `org_<id>.<table>`, from the separate uploads database. Step 5 item 4, which moves uploads into the hosted database (§8.2), makes it `<database>.<table>`, as A6 expects.

## D14. The privilege assertions run at startup, and a failure stops the start (24 November 2026)

**The question.** §9.4 says the seven privilege assertions run "at every startup and in CI", and §8.3 says the no-write check on external accounts "is also repeated at every startup". After step 5 item 1 (commit d3f86d5) they run only as tests: `tests/test_privileges.py`, and the shared check in `db/privileges.py`.

**Decision.** The API runs the seven §9.4 assertions, including the §8.3 write check on every registered external account, before it serves traffic. If any one fails, the API does not start, and the log names the assertion that failed.

**When.** Step 5 item 3, together with the startup repair of §7.5 and §13.3, which also runs before traffic. This is on the new machine, after the move.

## D15. A headline shows at most two decimals (24 November 2026)

**The question.** D11 shows a number at its column's database scale. An average comes back from PostgreSQL with a long scale, so a headline could read "80,991.428571428571".

**Decision.** A headline shows a non-integer value with at most two decimals: "80,991.43". Integers stay whole ("1,083"), and a value already at two decimals is unchanged ("482,140.00"). Only the headline is rounded. The rows keep their exact values.

**When.** After the move, on the new machine, with a test. It changes `_figure` in `api/routes_ask.py` (D11).

## D16. Apply anyway is decided against the live value the owner was shown (25 November 2026)

**The conflict.** §7.4 step 4 says apply anyway "raises a new request against the live value the owner was shown and merges it with the same statement. If the row has moved again, it goes stale again; nothing is overwritten." §10.5 says the server raises the new request "against the current live value", which reads as a fresh read at the moment of the click. They differ only when the row moves after the owner has looked: the second reading would then overwrite a value the owner never saw.

**Decision.** §7.4 wins. `POST /api/merges/{id}/resolve` takes `live_value`, required when the decision is `apply_anyway`: the "is now" value the owner was shown. The new request is raised against it and merged with the one-statement check of §7.4. If the row has moved again, the new request goes stale and the answer is 409 with the newest value; nothing is written. Without `live_value` the answer is 400.

**Why this is safe.** The value only feeds the check. A wrong value cannot write anything: the conditional UPDATE then matches no row. When it does write, the row really held that value, so the record is true.

**Where.** `core/merge.py` (`reraise_against_shown`), `api/routes_merges.py`, `api/schemas.py` (`ResolveIn.live_value`), pinned in `tests/test_contract.py`, tested in `tests/test_corrections.py`. The frontend sends the stale card's `live` value (step 4b, merges).

## D17. The clarifier's readings come from its term list, at both triggers (25 November 2026)

**The gap.** §4.1 step 5 says the clarifier offers "2–4 readings when candidate metrics score close together", and §5.2 asks back in the uncertain band only "if retrieval found 2–4 distinct readings". Neither says how readings are found. The code has found them since step 3 with a list of terms that have several defensible meanings ("best": revenue, growth or margin; "top", "performance", "recent"), not from retrieval scores.

**Decision.** Both triggers use that list (`core/clarifier.py`): step 5 asks back when a question has 2–4 readings; step 8 asks back when CodeT5's confidence is in the band (`CONFIDENCE_LOW` 0.47 to `CONFIDENCE_HIGH` 0.63), nothing was asked in this turn, and the question has 2–4 readings. Otherwise the band goes to Gemma. A detector built on retrieval scores is not built.

**What follows.** Because step 5 asks first, the step 8 trigger rarely fires on a fresh question: it is wired and tested (`tests/test_models.py`), and it is reported as such, not claimed as a separate behaviour seen live.

## D18. The hand-written set is the team's, collected by Garv (26 November 2026)

**The gap.** Step 8 item 9 says Garv writes 50 or more questions in his own words. The 60 questions scored were written by the team (Garv, Dhruv Chhatrawal, Kritant Poudnel) and combined by Garv, who confirmed they were written by hand.

**Decision.** They are reported as "60 hand-written questions, written by the team and collected by Garv Bhargava". Four questions that reused the examples of the brief were replaced before scoring; five were reworded by the team so that they ask about values the data holds. Nothing was tuned on them.

**Where.** `docs/step8-handwritten-questions-team.txt`; with gold SQL in `ml/data/handwritten.jsonl`; results in `ml/results/ablation-handwritten.jsonl` and `docs/results.md` §5.

## D19. The seventh suggested question shows a derived measure answered right (26 November 2026)

**The gap.** §11.4 fixes "Compare margin across product lines" as the low-confidence probe and allows rewording it if CodeT5 is confident; D9 already relabelled it "derived measure, answered locally". On the final models CodeT5 answered it, confidently, with unit costs, and every margin wording tried with revenue. A suggested question must not put a wrong answer on screen.

**Decision.** The probe asks "What is the average order value by region?", answered locally and checked against its gold query; the label is unchanged. `ml/synth.py`'s list of suggested questions follows (no split contains the new wording).

**Where.** `Frontend/src/screens/ask/probes.js`, `ml/synth.py` (`SUGGESTED`), `scripts/probes.py` checks all eight.

## D20. A measure no table records is refused before retrieval (26 November 2026)

**The gap.** §11.4: "a churn question is refused with the data that would be needed". Retrieval scores `customers` and `orders` close to a churn question (0.51, above every unanswerable panel question), so step 4 passed it and CodeT5 answered "no value".

**Decision.** `core/coverage.py` holds a short list of measures (churn, retention, attrition, satisfaction, NPS, salary, payroll, site traffic) with the data each would need. A question naming one is refused at step 4 unless the connection's tables, columns or descriptions name it, so an upload with a `churned_on` column is answered.

**Where.** `core/coverage.py`, `api/routes_ask.py` (`_schema_for`), `tests/test_pipeline.py`.

## D21. The clarifier asks only when the question leaves the measure unnamed (26 November 2026)

**The gap.** "Which was our best month by growth?" was asked back although it names its measure, and a chosen reading was folded in as "(interpreting as: Fastest growth, change month over month)", which CodeT5 read as the revenue question.

**Decision.** Each reading carries the measure it names. A question that already names one is not asked back; a chosen reading is written into the question as "… by growth?". The clarification event is unchanged (§10.6).

**Where.** `core/clarifier.py` (`resolved`), `api/routes_ask.py`, `tests/test_pipeline.py`.

## D22. Best month by growth or by margin stays a known limitation (26 November 2026)

**The gap.** §11.4 expects the best-month clarification to answer revenue (June 2025), growth (April 2025) or margin (March 2025). On the final models only revenue is right: CodeT5 answers growth with the revenue month and margin wrongly, and Gemma does no better (both models score 0 on these question shapes in the ablation records).

**Decision (Garv, 26 November).** Keep the behaviour and report it as a measured limitation; no retraining before the evaluation. In the demo the revenue reading is chosen. The QA report and the viva notes state it plainly.

## D23. One reading mode for analysts; Readout only for viewers (27 November 2026)

**The gap.** §3 has a Workbench/Readout switch on the Ask screen. Garv found it confusing in rehearsal: the person who should see a chart is decided by the grant, not by a button.

**Decision (Garv, 27 November).** No switch. An analyst grant is always answered in Workbench (chart, confidence); a viewer grant is always answered in Readout (no chart, no confidence, every row), as §3 requires for viewers. The API's `persona` field is unchanged.

**Where.** `Frontend/src/screens/Ask.jsx`, `session/SessionContext.jsx`, `screens/screens.test.jsx`.

## D24. The seal sits under the pipeline, not on the answer card (27 November 2026)

**The gap.** §3.5 draws the seal band (outcome, model, confidence, time, rows) across the top of every answer card, and a one-line summary above it. On screen it repeated what the pipeline already showed.

**Decision (Garv, 27 November).** The Ask screen has a pipeline rail on the right (the twelve steps, animated as each event arrives). The summary and the seal move to its foot, as a short list: outcome, model, confidence (analysts only), time, rows. Nothing is dropped: the same facts from the same events, in one place. The feed shows only the question and the answer.

**Where.** `Frontend/src/components/ask/Ladder.jsx` (`SealFacts`), `AnswerCard.jsx` (`sealOf`), `Turn.jsx`, `screens/Ask.jsx`, `components/Shell.jsx`.

## D25. No schema names in the explanation sentence (27 November 2026)

**The gap.** §11.4's deterministic and empty-result explanations ended with "Computed from public.orders." / "Looked in public.customers, public.orders.". Garv: schema names are not for the reader.

**Decision (Garv, 27 November).** The sentence no longer names tables. The source columns are still taken from the registry and kept on the `Explanation` and in `query_log`, so the answer stays checkable from the log. Notes on screen lead with "Note:", and an excluded-rows note names the column without its table.

**Where.** `Backend/core/explainer.py`, `tests/test_pipeline.py`; `Frontend/src/components/Strip.jsx`, `AnswerCard.jsx`.

## D26. One light theme, and a refreshed interface (27 November 2026)

**The gap.** The Frontend Specification's tokens define a dark ground with a light alternative, and a plainer front door and controls.

**Decision (Garv, 27 November).** Light theme only (the porcelain values became the only values; no theme switch). The front door shows the twelve steps as an animated orbit and the suggested questions, never an answer. Controls are rounder (8 px; cards 14 px), dropdowns use the browser's customisable select where available, uploads use a drop area, and the signed-in person is a menu at the top right. Ask is first in the navigator. All values still live only in `theme.css` (the colour audit stays at 0).

**Where.** `Frontend/src/styles/theme.css`, `components/door/`, `components/Shell.jsx`, `components/ui.jsx`, `screens/`.
