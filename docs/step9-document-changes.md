# Step 9: the exact lines to change in the documents

For Garv, to update the PDFs on the `Documents` branch. Every expected figure
is replaced by its measured value, with where it came from. The full table
is `docs/results.md`; the reasons for the changes are `docs/decisions.md`
(D18 to D22). No code changes with this step.

Abbreviations below: **HW** = the 60 hand-written questions; **ST** = the 271
held-out synthetic test questions; **dev** = the 168 development questions.

---

## A. Backend Specification v6.1

### A1. §5.5 Honest latency — replace the table and the paragraph under it

**Old table**

| Path | SQL ready + rows | Full answer including explanation |
|---|---|---|
| Local (CodeT5) | about 0.4 s | about 2 s (Gemma writes the explanation) |
| Fallback (Gemma generates) | about 1.8 s | about 3.5 s |

**New table**

| Path | SQL ready + rows | Full answer including explanation |
|---|---|---|
| Local (CodeT5) | 1.3 s median (0.7–2.6 s) | 10.5 s median (1.5–31.6 s) |
| Fallback (Gemma generates) | 45.6 s median (40.4–59.8 s) | 60.2 s median (56.3–66.8 s) |

**Old paragraph, last two sentences:** "These are expected figures for the GPU
laptop. The Backend branch measured CodeT5 at 1.4 s a question and Gemma at
about 25 s on a CPU; both are re-measured on the laptop before any figure is
quoted."

**New:** "Measured on the project laptop, CPU only, on 26 November 2026: 40
test questions through the real API (32 local, 5 fallback, 3 refused or
blocked), `scripts/timing.py`, `ml/results/timing.jsonl`. Gemma writes the
explanation on both paths, which is most of the local path's time on a CPU.
Generation alone: CodeT5 1.3 s and Gemma 28 s a question (medians)."

### A2. §12.3 — rename and replace the table

**Old heading:** "12.3 Expected figures (to be measured, not claimed)"
**New heading:** "12.3 Measured figures"

**Old table**

| Setting | Expected execution accuracy |
|---|---|
| Spider dev (unseen schemas) | 40–55% |
| Own warehouse, CodeT5 alone | 70–85% |
| Hybrid (CodeT5 + Gemma), the shipped system | 85–92% |
| Expected local coverage | about 70% |

**New table**

| Setting | Measured execution accuracy |
|---|---|
| Spider dev (unseen schemas) | not measured (Spider dev was used for retrieval only: strict recall@3 97.7%) |
| Own warehouse, CodeT5 alone | 36.7% on HW (60.5% on ST) |
| Hybrid (CodeT5 + Gemma), the shipped system | 53.3% on HW (60.9% on ST) |
| Gemma alone (the off-the-shelf baseline) | 53.3% on HW (25.5% on ST) |
| Local coverage (share answered by CodeT5) | 73.3% on HW (89.3% on ST) |
| Retrieval, recall@10 | 99.0% of needed tables on HW; every table for 59 of 60 |

**Old sentence under it:** "Always quote all three accuracy settings together, never one number alone."
**New:** "Always quote the hand-written and the synthetic figures together. The hand-written set
(60 questions written by the team) is the headline; nothing was tuned on it.
Records: `ml/results/ablation-handwritten.jsonl`, `ml/results/ablation-test.jsonl`."

### A3. §11.4, the suggested-questions table — two rows

- "Compare margin across product lines" → **"What is the average order value by region?"**,
  outcome "Answered locally: West first, five regions" (D19).
- Churn row: unchanged in wording; add "refused at step 4 by the measures list (D20)".

### A4. §5.2 — one sentence to add after the bands

"Measured on the development split, CodeT5's confidence is at least 0.76 on every question,
so the band is rarely reached; the thresholds were kept (sweep: 83.3% at 0.63, at most 83.9%)."

---

## B. Complete Logic

### B1. §12 "Numbers to know cold" — replace these rows

| Row | Old answer | New answer |
|---|---|---|
| Tables in the warehouse | 18 (the Backend branch seeds 6 today; 12 are being added) | 18 |
| Synthetic in-domain pairs | Target about 1,500, all execution-verified; regenerated for the 18 tables | 2,193, all execution-verified: 1,754 train, 168 development, 271 test |
| Held-out benchmark | 50+ hand-written pairs | 60 hand-written questions, written by the team, each with verified gold SQL |
| Model B | CodeT5-small, 60M parameters, about 3–4 hours per stage | CodeT5-small, 60M parameters; stage 1 took 38 minutes, stage 2 about 6 hours, on a CPU |
| Measured so far (6-table warehouse, 299 held-out questions) | MiniLM … 99.7% (38.5% off the shelf). CodeT5: 55.5% … 1.4 s | **Rename "Measured (18-table warehouse)":** MiniLM recall@10 99.0% on HW; strict recall@3 92.2% on ST (56.1% off the shelf). Execution accuracy on HW: hybrid 53.3%, Gemma alone 53.3%, CodeT5 alone 36.7%, without retrieval 11.7%, Spider-only 1.7%. On ST: 60.9%, 25.5%, 60.5%, 12.9%, 3.7% |
| Expected (planning estimates, not measured) | Spider dev 40–55%; own warehouse 70–85%; hybrid 85–92% | **Delete the row** (replaced by the one above) |
| Latency, rows ready (expected on the GPU laptop, to be measured) | About 0.4 s local; about 1.8 s when Gemma writes the SQL | **"Latency, rows ready (measured, laptop CPU)":** 1.3 s local; 45.6 s when Gemma writes the SQL (medians) |
| Latency, full answer (expected, to be measured) | About 2 s local; about 3.5 s via Gemma | **"(measured)":** 10.5 s local; 60.2 s via Gemma (medians) |
| Expected local coverage | About 70% | **"Local coverage (measured)":** 73.3% on HW, 89.3% on ST |

Add one row: **"Panel and demo"** — "104 panel questions: all ended in an answer, clarification,
refusal or block; 0 replies with SQL; every cross-company request refused 403. The 22-step demo:
23 of 23 checks, twice."

### B2. Other passages that quote expected figures

- **Page with "Why not use the fallback for everything?"**: "CodeT5 takes about 1.4 seconds a question
  and Gemma about 25" → "CodeT5 takes about 1.3 seconds a question and Gemma about 28 (measured on
  the laptop CPU)". Add: "On questions people wrote, Gemma alone is as accurate as the hybrid (53.3%),
  but each of its answers takes about a minute on this laptop."
- **Trace A**: "Expected on the GPU laptop: rows in about 0.4 seconds, the whole answer with its
  explanation in about 2. These are targets until measured." → "Measured on the laptop CPU: rows in
  about 1.3 seconds, the whole answer with its explanation in about 10." Also note that on the final
  models this question was written by Gemma after CodeT5's query failed (route fallback, escalated),
  and the answer is still West, 482,140.00.
- **Model section**: "Both models are already trained and measured in the Backend branch, on its 6-table
  warehouse. They are retrained on the 18-table warehouse before the end-term … and the numbers in §12
  are re-measured." → "Both models were retrained on the 18-table warehouse and re-measured; the numbers
  are in §12."
- **Thresholds**: "Today the edges are the old single threshold, 0.55, plus and minus 0.08 … The centre of
  the band moves to that knee" → "The edges are 0.47 and 0.63. The sweep on the development set found
  no knee to move to: CodeT5's confidence is at least 0.76 on every development question, so accuracy is
  flat from 0.40 to about 0.95 (83.3% at 0.63, at most 83.9%) and falls only above 0.98. The edges were
  kept; the plot goes in the results chapter."
- **Trace B (best month)**: add after the clarification: "Measured: the revenue reading answers June 2025,
  691,965.72. The growth and margin readings are a known limitation of both models (D22)."

### B3. Viva questions (§13 of Complete Logic) — answers to update

- "What accuracy does it reach?" → "On 60 questions the team wrote: 53.3% for the system as served;
  retrieval finds every needed table for 59 of 60. On synthetic test questions: 60.9%."
- "Why is the hand-written number lower?" → "CodeT5 learned the training templates' wording; people word
  things differently. Gemma does better on human wording but takes about a minute a question on a CPU."
