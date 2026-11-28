# Step 5: contract gaps found while planning step 4b

24 November 2026. From the frontend session, after reading the `v61/3-api` contract with `git show` (read-only).

What the React app's step 4b needs that the step 3 API (`v61/3-api`) does not provide, with the field or route to add and the spec section. **(B)** marks what blocks a 4b item or a §14.2 demo step.

Garv's decisions (24 November 2026):

- Gaps 1–10, 13 and 14: the frontend builds against the shapes below, marked in `Frontend/src/api/contract.js` as "PROPOSED (step 5)". The backend adds them in step 5.
- Gap 3: the client re-asks `resolved_question` unless the backend adds a rerun route.
- Gaps 11, 12, 15 and 16: left out of 4b. "Your activity" uses threads for now. No invented or placeholder figures.

## The gaps

| # | 4b needs | `v61/3-api` today | Field or route to add | Section |
|---|---|---|---|---|
| 1 **(B)** | Where the missing cells are, so an incomplete answer can mark them and take a value (Q6). For a SUM, the excluded rows aren't in `rows[]` at all | `incomplete = {excluded_rows, column}` | `incomplete = {excluded_rows, column, table, pk_column, rows[]}`. `rows[]` holds the excluded rows themselves, keyed by column and including the key, as the mockup's nine-shipment table shows | §4.4 "cells to fill", §7.1, §10.6, §11.4; demo 15–16 |
| 2 **(B)** | Which cells in a member's answer are their own pending values (4b item 1) | Only `seal.used_pending` | `answer.pending_cells: [{row, column}]` (row = index into `rows`), and the same for `incomplete.rows` | §7.3, §10.6; demo 16 |
| 3 **(B)** | The open answer recalculating after a correction. `recalculated: true` says to do it, but no route does it. Re-asking would regenerate the query, could clarify again, and writes a new log row | Nothing | `POST /api/ask/{message_id}/rerun`: re-runs steps 9–12 on the stored, validated query and streams like `/clarify`. The alternative is a spec note that the client re-asks `resolved_question` | §7.2 step 4, §7.3, §10.4; demo 16, 18, 19 |
| 4 **(B)** | The primary-key column, which every correction must send as `pk_column` (needed by the Fill-a-gap form) | `SchemaTable` has no key | `SchemaTable.primary_key: str \| null` (from `schema_registry.is_pk`) | §10.3, §11.1, §7.2 |
| 5 **(B)** | "Owner marked it read-only" told apart from "no key", "external" and "viewer". Needed for the C3 strip and the switch's state | One `editable` flag covers all four | `SchemaTable.read_only: bool` and `SchemaTable.not_editable_because: "external" \| "read_only" \| "no_primary_key" \| "viewer" \| null` | §6.2, §8.1, §10.2, §11.1 `editable_tables.marked_by`; tests 134, 135 |
| 6 **(B)** | Corrections on uploaded tables | `editable` and schema `editable` are true only when the connection's kind is `internal`, so uploads are never correctable. This is a backend fix, not a contract change | Treat `uploaded` as hosted | §8.1, §8.2 (`_row_id` "so the table is editable"), §14.1 Ingestion; step 5 item 4 |
| 7 **(B)** | The corrected column of a merge request, and its database | `row_key` is `"shipment_id=84120"`; no column, no connection | In `MergeItem`: `column`, `pk_column`, `pk_value`, `connection_id`, `connection_name` | §7.3 step 3, §10.5 |
| 8 **(B)** | Telling a member why a request was rejected, and when it was decided | Missing from `MergeItem` | `MergeItem.reason: str \| null`, `MergeItem.decided_at: datetime \| null` | §7.4 step 5, §11.1 `merge_requests.decided_at` |
| 9 **(B)** | Which database a past thread was on, so it can continue (the ask needs `connection_id`) | Not on threads or messages | `ThreadOut.connection_id` (or on each message) | §10.4, §11.1 `threads`; demo 12 |
| 10 | The server's time on a re-rendered past answer (A3). The stored turn has `{event, data}` but no `done` | `MessageOut` has no latency | `MessageOut.latency_ms`, and `answer` typed as `{event, data} \| null` | §10.4, A3 |
| 11 | Organisation tiles: "Served locally" and "Most asked, last 30 days" with clarification rates | No route | `GET /api/org/activity` returning `{questions, served_locally, clarification_rate, most_asked: [{question, asked, clarified, served_locally}]}`, over the §12 filter | §12.2 definitions, §3.3 |
| 12 | "Your activity", including requests that never became a message (a rate limit, for example). Building it from threads also takes one call per thread | Threads only | `GET /api/activity` returning `[{question, outcome, route, created_at, message_id?}]`: own rows only, or `?person_id=` for an owner | §3.3 "own activity", §12.1 |
| 13 | Row count before loading ("4 columns, 14,208 rows", "Load 14,208 rows") | `PreviewOut` has no count | `PreviewOut.row_count: int` | §8.2 Accept (500,000-row cap) |
| 14 | The final name shown, and a name clash refused, before anything is created | Clashes are refused only on `POST /api/datasets` | `POST /api/datasets/preview` also takes `destination` and returns `created_object` and `refused: str \| null` | §8.2 Choose destination, Re-upload (v6.1) |
| 15 | Invitations already sent (the "1 invitation sent" tile) | No route | `GET /api/org/invitations` returning `[{id, email, grants, expires_at, accepted_at}]` | §11.1 `invitations` |
| 16 | The mockup's merge card context: the rest of the row, and who set the live value | Not sent | `MergeItem.row: {col: value}`, `MergeItem.live_set_by: str \| null` | Mockup only; §7.4 requires just was, proposed and is now, so this can be dropped |

## Two more things noticed in step 3 (not contract gaps)

- **Stale requests leave the overlay.** After any decision, `resolve` rebuilds the member's overlay without stale requests ("stale ones are gone from their answers"). §7.3 says the overlay is rebuilt from the member's open **and stale** requests. It's worth raising for step 5.
- **Corrections log their write statement.** The correction and undo routes put that statement in `query_log.generated_sql`. That's fine (it never reaches a client), but the contract test should keep confirming no correction response carries it.
