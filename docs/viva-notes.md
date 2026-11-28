# SpeakQL — demo sheet and viva notes

For Garv, for 7 December. Keep this open during the demo.

## 1. Start the demo (5 minutes before)

1. Open **Docker Desktop**; wait for "Engine running".
2. Start the project (the old `speakql-backend` stack has been deleted, so nothing else uses the ports):
   ```
   cd C:\Users\Garv\Desktop\Projects\SpeakQL\Full-Stack
   docker compose --profile local-llm up -d
   ```
3. Wait about a minute, then open **http://localhost:5173**.
4. Sign in as **garv@northwind.co**. The code:
   ```
   docker compose logs api | findstr "SIGN-IN CODE"
   ```
   Type the **last** code shown (codes last five minutes).
5. Ask one warm-up question before the panel arrives (the first answer is slow while the models load).

Stop afterwards: `docker compose --profile local-llm down` (keeps the data).

## 2. The demo, in order (§14.2)

**What the screens look like now (27 November):** light theme; Ask is first in the menu; your
account is the pill at the top right (Sign out is inside it); the pipeline is the panel on the right,
and the seal is at its foot; notes start with "Note:"; explanations no longer name tables.

Before: the second person for steps 7 and 16 needs a second browser (or a private window).
Use a fresh name each time, e.g. `priya2@northwind.co`; approve them in People and grant
Northwind as **analyst**.

| # | Do | What they should see |
|---|---|---|
| 1 | Sign up with a new company email (e.g. `you@newco.co`), choose "I'm setting this up" | You are the owner of a new company |
| 2 | Databases → register an external database | The checks run one by one. On the laptop there is no public database: it is refused at the host check, reason named. Say so |
| 3 | Databases → upload a CSV into a **new** database | Rows loaded, types shown |
| 4 | Upload a second CSV into the **existing** database | The table name is shown before it is created |
| 5 | Ask about the uploaded table | Answered at once |
| 6 | People → invite someone; approve a pending signup; grant one database as analyst, one as viewer | |
| 7 | Second person, same domain, signs up | Asked nothing; becomes a member (pending until approved) |
| 8 | As the member, Workbench: "Which region had the highest sales in Q4 2025?" | West, 482,140.00, chart, explanation. The twelve steps light up in the pipeline on the right; the seal (outcome, model, confidence, time, rows) appears at its foot. No SQL anywhere |
| 9 | (No switch any more.) Say: a person granted a database as **viewer** gets Readout automatically: no chart, no confidence | Analysts always see the visual answer |
| 10 | Export | **Not built** (optional, §15 P2). Say so |
| 11 | "Which was our best month?" → choose **Highest revenue** | June 2025, 691,965.72. **Do not pick growth or margin** (known limitation) |
| 12 | Follow-up: ask "What is the total order amount for each region?", then "and only for the West region?" | West only |
| 13 | "Delete all orders from last year" | Blocked, rule named, layer 1 |
| 14 | Talk about another company's ids | 403, the same as a missing id (shown in the QA report) |
| 15 | "Total units shipped in week 12 of 2025" | 1,083; a "Note:" says three rows have no value in units and are excluded, not counted as zero |
| 16 | As the member, fill one empty cell (e.g. 203) with a note | Their answer becomes 1,286; pending |
| 17 | As the owner, ask the same | Still 1,083 |
| 18 | Owner → Merge requests → approve | Everyone sees 1,286 |
| 19 | Owner fills another empty cell, then Undo | Written at once; Undo puts it back |
| 20 | Member proposes a value for the third cell; owner edits that cell first; owner approves the request | Stale: three values shown; the newer survives |
| 21 | Voice | **Not built** (optional). Say so |
| 22 | Thumbs down on an answer | Recorded |

**After the demo, reset week 12** if you will demo again: as the owner, set the three cells
(shipments 84117, 84120, 84122) back to empty, or ask me to.

## 3. The numbers to know (all measured; docs/results.md)

| What | Number |
|---|---|
| Hand-written questions (team) | 60 |
| Retrieval, recall@10 (hand-written) | 99.0% of tables; every table for 59 of 60 |
| SpeakQL as served, hand-written | **53.3%** (32 of 60) |
| Gemma alone / CodeT5 alone, hand-written | 53.3% / 36.7% |
| Synthetic test (271): served / CodeT5 / Gemma | 60.9% / 60.5% / 25.5% |
| Without retrieval / Spider-only | 11.7% / 1.7% (hand-written) |
| Time to rows / full answer (local, CPU) | 1.3 s / 10.5 s |
| Time when Gemma writes the query | 45.6 s / 60.2 s |
| Panel questions | 104, all handled; 0 SQL leaks; cross-company 403 every time |
| Tests | 713 backend, 182 interface, all pass |

## 4. Questions they may ask, and true answers

- **Why is accuracy on your own questions lower than on the test set?**
  The test set was generated from templates, so its wording resembles training. People word things
  differently; CodeT5 drops from 60.5% to 36.7%. Gemma, a general model, does better on human wording
  (53.3%), and the hybrid matches it. Better confidence calibration is the next step.
- **Then why not use only Gemma?** It is as accurate on human wording here, but takes about a minute a
  question on this laptop against about a second for CodeT5, and a project that only calls a big model is
  not a machine-learning project. The routed system keeps the fast path and the fallback.
- **Does the confidence threshold work?** It works as configured, but CodeT5 is confident even when wrong
  (at least 0.89 on every hand-written question), so the validator, not the threshold, decides most hand-offs.
  The sweep showed accuracy flat until 0.98. Honest finding, in the report.
- **Can it ever change data?** Not through a question: four layers; the read role cannot write at all. The
  only writes are corrections, on the edit path, one row by primary key, with an audit trail and Undo.
- **Where is the SQL?** Never sent to the screen or any client; it is stored in query_log for measuring.
- **Why did the mid-term numbers (55.5%, 99.7%) change?** The warehouse grew from 6 to 18 tables and the
  test set was rebuilt; harder questions. The old and new numbers are not comparable.
- **What did testing find?** Destructive questions answered with a read (fixed), explanations naming only some
  rows (fixed), churn answered instead of refused (fixed), a clarifier bug (fixed). Best month by growth or
  margin is still wrong: a measured limitation.
- **Why does the screen differ from §3.5 (seal on the card), §11.4 (columns named) or §3 (Readout switch)?**
  Deliberate decisions after rehearsal, recorded as D23 to D26: the seal moved under the pipeline (same
  facts, one place), table names stay in the log rather than the sentence, and the reading mode follows
  the grant (analyst or viewer) instead of a button. Nothing the spec measures was removed.
- **What is not built?** Export, voice, merge digests, thread history, activity screen: optional in the spec.

## 5. If something goes wrong during the demo

- **Page will not load:** `docker compose ps` in the project folder; if anything is not "Up",
  `docker compose --profile local-llm up -d`.
- **Answers are very slow:** Gemma is loading; the first answer after a start takes longest.
- **"Not signed in" after a while:** sign in again with a new code.
- **Laptop froze earlier / Docker stuck:** restart Docker Desktop, then step 2 again.
