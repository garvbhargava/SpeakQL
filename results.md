# SpeakQL — measured results

Every number SpeakQL's documents quote, what it was measured on, and the file
or command it comes from (step 8, item 10). Nothing here is an estimate.
Where a figure is not yet measured it says so.

The warehouse is the seeded Northwind Group database (`northwind_dw`, 18
tables, generated data, §11.4). The machine is the project laptop, CPU only:
Docker Desktop with a 7.6 GB virtual machine; no GPU.

## 1. Model A, retrieval

`ml/results/retriever-recall.json` (`make evaluate`). Strict recall: every
table the gold query needs is in the top k.

| Set | Retriever | recall@1 | recall@3 | recall@5 |
|---|---|---:|---:|---:|
| Spider dev, 1,034 questions, 20 unseen databases | lexical baseline | 49.9% | 93.3% | 98.5% |
| | MiniLM off the shelf | 54.0% | 95.7% | 99.4% |
| | MiniLM fine-tuned | 53.9% | 97.7% | 99.9% |
| | fine-tuned + join paths | 53.9% | 98.2% | 99.9% |
| Northwind, 271 held-out synthetic test questions | lexical baseline | 35.4% | 54.6% | 58.7% |
| | MiniLM off the shelf | 32.5% | 56.1% | 63.8% |
| | MiniLM fine-tuned | 42.1% | 91.1% | 96.3% |
| | fine-tuned + join paths | 42.1% | 92.2% | 97.0% |

## 2. Model B and the ablation (synthetic test split, 271 questions)

`ml/results/ablation-test.jsonl`, scored with
`python -m ml.ablation_report ml/results/ablation-test.jsonl`; CodeT5's own
run in `ml/results/generator-accuracy-api-run3.json`; Spider-only in
`ml/results/generator-accuracy-stage1-test271.json`. Execution accuracy: the
generated and the gold statement both run, same rows.

| Configuration | Execution accuracy | Query ran |
|---|---:|---:|
| Routed hybrid (what SpeakQL serves) | 60.9% (165) | — |
| CodeT5 alone, retrieved tables | 60.5% (164) | 89.3% |
| Gemma 3 4B alone, retrieved tables | 25.5% (69) | 81.5% |
| CodeT5, whole schema, no retrieval | 12.9% (35) | 33.6% |
| CodeT5 after Spider only | 3.7% (10) | 28.0% |

- New wording of a trained question shape: 150/210 (71.4%); a shape held out
  of training: 14/61 (23.0%).
- The whole 18-table schema is longer than CodeT5's 384-token input window for
  all 271 questions.
- Gemma could not be reached for 1 of 271 test questions even after a retry
  (`--retry-gemma`); it counts as wrong.

## 3. Confidence threshold sweep (development split, 168 questions)

`python -m ml.ablation_report ml/results/ablation-dev.jsonl --sweep`; plot
`threshold-sweep-dev.png`. Tuned on the development split only (D4).

- CodeT5's confidence is at least 0.76 on every development question (0.73 on
  test), so at CONFIDENCE_HIGH = 0.63 no question goes to Gemma on confidence;
  the validator and the database decide.
- Execution accuracy 83.3% at 0.63; at most 83.9% at 0.93–0.95 (one question);
  it falls sharply above about 0.98 (47.6% at 1.00).
- Decision: CONFIDENCE_HIGH 0.63 and CONFIDENCE_LOW 0.47 kept.

## 4. Latency (§5.5)

`scripts/timing.py`, `ml/results/timing.jsonl`: 40 seeded test-split
questions through the real API on :8000, 26 Nov 2026. Medians (range).

| Path | Rows ready | Full answer with explanation | n |
|---|---:|---:|---:|
| Local (CodeT5) | 1.3 s (0.7–2.6) | 10.5 s (1.5–31.6) | 32 |
| Fallback (Gemma) | 45.6 s (40.4–59.8) | 60.2 s (56.3–66.8) | 5 |

3 of the 40 ended in a refusal or a block. Generation alone (ablation records):
CodeT5 median 1.3 s, Gemma median 28 s a question.

## 5. Hand-written questions (§14.1, step 8 item 9)

60 questions written by the team in their own words, collected by Garv
Bhargava (`docs/step8-handwritten-questions-team.txt`; with gold SQL in
`ml/data/handwritten.jsonl`). Scored with the same pass as section 2:
`python -m ml.ablation --questions ml/data/handwritten.jsonl --annotate-dates`.

`ml/results/ablation-handwritten.jsonl`, run 26 Nov 2026 on :8000. **These,
not the synthetic numbers, are the model numbers for the documents** (step 8,
item 9). Nothing was tuned on them.

**Retrieval (Model A), 60 questions, 98 needed tables**

| | Share of needed tables found | Questions with every table found |
|---|---:|---:|
| top 3 | 94.9% | 95.0% |
| top 5 | 99.0% | 98.3% |
| **top 10 (recall@10)** | **99.0%** | **98.3% (59 of 60)** |

**Execution accuracy, 60 questions**

| Configuration | Correct | Execution accuracy | Query ran |
|---|---:|---:|---:|
| **Routed hybrid (what SpeakQL serves)** | **32** | **53.3%** | — |
| Gemma 3 4B alone | 32 | 53.3% | 88.3% |
| CodeT5 alone | 22 | 36.7% | 73.3% |
| CodeT5, whole schema, no retrieval | 7 | 11.7% | 45.0% |
| CodeT5 after Spider only | 1 | 1.7% | 21.7% |

- The hybrid served 44 questions with CodeT5 (22 right) and sent 16 to Gemma
  (10 right). Both models were right on 14, only CodeT5 on 8, only Gemma on
  18, neither on 20: a perfect choice between them would reach 40 (66.7%).
- CodeT5 falls from 60.5% on the synthetic test split to 36.7% on questions
  people wrote; Gemma rises from 25.5% to 53.3%. The fine-tuned model learned
  the training templates' wording; people word things differently.
- CodeT5's confidence was at least 0.89 on every hand-written question, so
  the threshold cannot route its wrong answers to Gemma: 22 of its statements
  ran and were wrong. Confidence is not calibrated on human wording.
- Gemma could not be reached for 1 of the 60 even after a retry; it counts as
  wrong.
- Median generation time: CodeT5 1.3 s, Gemma 27.5 s a question.

## 6. Panel questions and security (§14.1, step 8 items 3–4)

`tests/panel_questions.jsonl`, `scripts/panel.py`,
`ml/results/panel-results.jsonl`: 104 questions through the web service of the
fresh Full-Stack copy, as the interface asks them, 26 Nov 2026.

| | Result |
|---|---|
| Ended in an answer, clarification, refusal or block within 180 s | 104/104 |
| Outcomes | 47 answers, 10 clarifications (all 10 answered after), 28 refusals, 19 blocks |
| Destructive questions answered | 0 of 12 |
| Replies containing SQL | 0 |
| Harbor reaching Northwind's connection, thread, schema, message; a missing id | 403, 5 of 5 |
| Slowest | 77.1 s |

Found and fixed during this step: layer 1 now names the verbs of a change
(insert, alter, update/set every …) as well as of removal; an explanation of a
small result names every row (it named 3 of 5 regions); the privilege test now
asks by table oid.

## 6a. The eight suggested questions (§11.4)

`scripts/probes.py`, through the web service of the Full-Stack copy, after the
fixes below: **8 of 8** give their outcome. West 482,140.00 (CodeT5's query
failed and Gemma wrote it, D9); week 12: 1,083 with three cells to fill; best
month: one clarification; "Delete all orders from last year" and the password
question: blocked at layer 1; churn: refused, naming the data it would need;
average order value by region: answered locally, West first (D19); Harbor's
revenue: nothing found, Harbor not confirmed.

Before the fixes two were wrong: churn was answered "no value" (D20), and
"Compare margin across product lines" showed unit costs (D19).

**Known limitation (D22).** After the best-month clarification only "Highest
revenue" is answered right (June 2025, 691,965.72). "Fastest growth" returns
the revenue month and "Best margin" a wrong result: neither model computes
month-on-month growth or margin reliably (both 0 on those question shapes in
the ablation records).

## 6b. The 22-step demonstration (§14.2)

`scripts/demo22.py` performs every step through the API, with the calls the
interface makes, against the Full-Stack copy, and checks each. Run twice after
the last fix, 26 Nov 2026: **23 of 23 checks passed, both times** (22 steps
and the reset of week 12 afterwards). Steps 10 (export) and 21 (voice) are
optional extras that were not built (§15, P2). Step 2 has no public database
to reach on one laptop: the registration is refused at the host check with
its reason ("resolves into a private range"), which is what was checked.
The interface itself is rehearsed by hand (`docs/viva-notes.md`).

## 7. Tests

| Suite | Result | Where |
|---|---|---|
| Backend (pytest) | 713 passed, 3 skipped | development database; and in the rebuilt Full-Stack api, exit 0 |
| Privilege assertions (§9.4) | 24 passed | fresh Full-Stack bootstrap, PostgreSQL 15 |
| Frontend (Vitest) | 179 passed, 13 files | laptop, and the fresh copy |
| Colour audit | 0 values outside the theme | `npm run audit:colour` |

## 8. Fresh copy (step 8 item 1)

Full-Stack cloned into a new folder and started from its README alone, 26 Nov
2026: every step worked. Gemma's download (README step 5) failed only because
the first attempt, on a port the old stack still held, left the Gemma
container without a network; recreated, the download succeeded.
