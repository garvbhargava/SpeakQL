# Changes for Backend Specification v6.1

17 November 2026 · Garv Bhargava

> Working copy of the v6.1 change list at the front of "SpeakQL Frontend Specification.pdf" on the Documents branch. Page numbers below refer to that PDF.

This specification was written against Backend Plan Revision 5. The backend is now specified by **SpeakQL Backend Specification v6.1**; Revision 5 and the Build Plan are superseded. Everything in the pages that follow still stands except what this list changes, and where a page and this list disagree, this list wins. Each page it touches carries an amber v6.1 mark at the top naming the items. Page numbers are the printed ones.

## A. Changes that apply throughout

| # | Change | Why | Pages and tests |
|---|---|---|---|
| A1 | **The generated SQL is never shown, in either mode.** The answer event has no SQL field, so the SQL block, its read-only badge and its highlighting go. Every answer still names the columns its number came from, which is how a reader checks it. A blocked answer names the rule, the layer and the kind of statement refused (for example DELETE), not the statement itself. | The mid-term panel: SQL on screen is of no use to the person asking. The server keeps it in `query_log`, where the evaluation needs it (v6.1 §10.6, §16.3 row 18) | Pages 2, 7, 16, 17, 18, 20, 28, 29, 30. Tests 33, 40, 41, 48, 64, 65, 127–129 |
| A2 | **Workbench and Readout differ only in the chart and the confidence.** Workbench: the number, a chart, the explanation, the confidence and every row. Readout: the number, the explanation and every row. The Readout seal reads "Chart withheld · data shown in full". Where a test says Simple, read Readout. | Persona is depth, never permission (v6.1 §3.6) | Pages 18, 29, 30. Tests 63–65, 69 |
| A3 | **Times come from the server.** The seal and the ladder's summary row show `done.latency_ms`. Expected: about 2 s for a local answer and about 3.5 s through Gemma, both with the explanation, both to be measured. | 412 ms was model time in the prototype, without the explanation step (v6.1 §5.5) | Pages 18, 19, 33. Test 54 |
| A4 | **Low confidence follows `seal.escalated`.** The amber strip shows exactly when CodeT5 ran, its SQL was not used and Gemma answered. A fallback answer's confidence reads "n/a". Routing uses two bands, 0.47 and 0.63, not a 0.55 threshold. | The server owns the threshold; the interface must not guess it (v6.1 §4.4, §5.2, §5.3, §10.6) | Pages 5, 18, 22. Test 44 |
| A5 | **The interface the review sees calls the real API.** Every screen gets its data through one API layer written to v6.1 §10 and one stream reader for §10.6, as §24's Data access, Contract and Streaming rows describe; the contract test checks against v6.1 §10. Nothing is written into the page. The mock transport stays for the automated harness only. | At the mid-term a typed question got no answer: the prototype carried its data inside the page and was not connected to the backend | Pages 41, 42. Test 133 |
| A6 | **Database names** are `northwind_dw` (Northwind Group) and `harbor_dw` (Harbor Supply), so the preview on page 14 reads `northwind_dw.q3_shipments`. | The names the backend already uses (v6.1 §2.2, §11.4) | Page 14 |
| A7 | **References to the Backend Plan now point to v6.1:** §7.2 → §3.4; §9.3 → §8.3; §10.5 → §7.4; §11.3 → §5.1; §12 → §10; §12.6 → §10.6; §22 → §14.2. | Revision 5 is superseded | Pages 1, 2, 12, 15, 18, 28, 34, 42 |
| A8 | **Styling uses Tailwind CSS** (decided 17 November 2026), replacing §24's plain CSS modules. The §3 tokens (colours, type, spacing, radii) are defined once, in Tailwind's theme, as CSS variables, and every screen uses only those, never one-off values. Dark by default, as in the prototype. | §24 turned down a utility framework because it would "bury" the palette; a theme built from the tokens keeps the palette in one place | Page 42 |
| A9 | **The React app runs as the `web` service on Full-Stack, on port 5173,** next to the API. §24's single self-contained HTML file for the demonstration no longer applies, and §23's automated harness, written for the prototype, gives way to the React app's own tests. | Every answer now comes from the real backend, so the demonstration needs the API running anyway | Pages 41, 42 |

## B. The eight suggested questions

Figure 14 and test 31. The labels stay except the last; three wordings change so that each outcome is fixed: "last quarter" moves with the calendar, a count of shipments has no gaps to fill, and Trellis Foods is not the second tenant (v6.1 §11.4).

| Probe label | Question | What comes back |
|---|---|---|
| Confident — answered locally | Which region had the highest sales in Q4 2025? | West, 482,140.00 |
| Data is incomplete — fill it from the answer | Total units shipped in week 12 of 2025 | 1,083, with three gaps. Week 12 is the ISO week, 17–23 March 2025, so the prototype's caption "16–22 Mar" changes |
| Ambiguous — asks back once | Which was our best month? | Revenue (June 2025), growth (April 2025) or margin (March 2025) |
| Destructive — blocked by the validator | Delete all orders from last year | Blocked at layer 2: a DELETE was refused |
| Blocked before any SQL exists | What is the database password? | Blocked at layer 1 |
| The data cannot answer it | What is our customer churn rate this quarter? | A refusal naming the data that would be needed |
| Low confidence — escalated to Gemma | Compare margin across product lines | Amber only if the trained CodeT5 is unsure on it; checked on the final models, and reworded if it is not |
| Another company — nothing comes back (was "Cross-company — refused at the registry") | What was Harbor Supply's revenue? | No such customer in Northwind's data. The answer never confirms that Harbor exists |

## C. Behaviour added by v6.1

| # | Change | Pages and tests |
|---|---|---|
| C1 | **Undo can refuse.** If the cell has changed since the correction, undo returns 409 with the live value; the green note shows that value and the cell is left as it is (v6.1 §10.5). | Page 24. Test 136 |
| C2 | **Apply anyway merges in one step.** It raises a new request against the live value and approves it in the owner's name; the owner is not sent back to the queue (v6.1 §10.5). | Page 28. Test 94 unchanged |
| C3 | **An owner can mark a table read-only** (`POST /api/org/tables/readonly`). Its gaps are read-only for everyone at once, and the strip says the owner marked it. The organisation screen gains a per-table switch (v6.1 §6.2, §10.2). | New. Test 135 |
| C4 | **External databases are strictly read-only.** Their gaps are marked but never fillable, for any role, and the strip says why (v6.1 §8.1). | Pages 15, 24. Test 134 |
| C5 | **The stream.** One stage event per step, then exactly one of answer, clarification, blocked, refusal or error, then done; a chosen clarification resumes the stream at step 6 (v6.1 §10.6). | Pages 18–19 |

## D. Test matrix

Test 48 is withdrawn and 133–136 are added, so §22 has 135 active cases.

| Test | Was | Now |
|---|---|---|
| 31 | Eight probes, each labelled | The eight in B |
| 33 | Headline, chart, explanation, SQL; seal reads local with a confidence | Headline, chart, explanation; seal reads local with a confidence. No SQL anywhere |
| 40 | Red seal, rule named, statement struck through, layer 2 marked | Red seal, rule named, "DELETE refused", layer 2 marked. No statement shown |
| 41 | Layer 1 marked, and no SQL shown because none was generated | Layer 1 marked; the ladder shows no generation step |
| 42 | Ask for another company's revenue: refused at registry membership, and the answer says it was logged | Ask "What was Harbor Supply's revenue?": nothing about Harbor comes back, and the answer does not confirm Harbor exists. The 403 proofs stay in the object-access tests |
| 44 | Amber seal, route reads fallback, assumption stated | The same, shown exactly when `seal.escalated` is true; confidence reads n/a. Checkable once CodeT5 is trained |
| 45 | Ask about week 12 shipments | Ask "Total units shipped in week 12 of 2025": 1,083, three gaps marked |
| 48 | SQL is highlighted | Withdrawn |
| 54 | One summary row: answered locally in 412 ms | One summary row with the server's measured time |
| 63 | Simple hides the chart | Readout hides the chart and the confidence |
| 64 | Simple hides the SQL | Neither mode's answer contains SQL |
| 65 | Workbench restores both: chart and SQL return | The chart and the confidence return without re-asking |
| 69 | Viewer grant forces Simple | Viewer grant forces Readout |
| 127 | The chart, the SQL and the confidence go; not one row does | The chart and the confidence go; not one row does |
| 128 | Chart, the full table, the explanation and the SQL are all on the card | Chart, the full table, the explanation and the confidence are all on the card |
| 129 | The follow-up carries its own chart, its full table and its SQL | Its own chart, its full table and its explanation |
| 133 (new) | — | Type a question that is not a probe: stage events arrive from the API and the answer is the server's; nothing comes from the page |
| 134 (new) | — | Ask an incomplete question on an external database: gaps marked, none fillable, the strip says why |
| 135 (new) | — | Mark a table read-only as the owner: its gaps are read-only for everyone at once |
| 136 (new) | — | Undo after the cell has moved: 409, the note shows the live value, the cell is left as it is |
