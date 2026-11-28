# SpeakQL: final handoff (24 November 2026, 15:50 IST)

> **UPDATE, 15:50: the work continues on the SAME computer, under a new Claude account.**
> Nothing moves. The folders, Docker, the :8000 database (17 Nov data, D8), the `.env` files and the
> models all stay exactly where they are. **Skip section 3 (setup); it is only needed if the project
> ever moves to another computer.** GitHub and SpeakQL-private are now the off-machine backup.
> To resume: the backend session restarts its test stack with
> `docker compose -p speakql-step3 start` (in `Backend-step3`), and both sessions continue from section 5.

This replaces `handoff-2026-11-24.md`, which stays as the detailed record of 24 November.
Everything is also backed up on GitHub (section 1).

**Before acting on anything here, check the real state** (branch, commit, `git status`,
containers). This file describes the state at the move.

---

## 1. Where everything is

| What | Where |
|---|---|
| Code (all branches) | **github.com/garvbhargava/SpeakQL** (PUBLIC) |
| `docs/`, `CLAUDE.md`, `.claude/`, all evidence (`SpeakQL-backups`), the database dump (passwords removed) | **github.com/garvbhargava/SpeakQL-private** (PRIVATE), branch `main` |
| Models | Release **`models-2026-11-24`** on SpeakQL-private: Run 3 generator, Run 3 retriever, stage-1 generator, step-1800 backup (model + optimiser), SHA256SUMS |
| Exact setup commands | `docs/migration-backend.txt` and `docs/migration-frontend.txt` (in SpeakQL-private) |
| Every decision, in full | `docs/decisions.md` (D1–D15) |
| Rules for Claude Code | `CLAUDE.md` (and `.claude/settings.json`) |

**Never push** anything from SpeakQL-private (docs, evidence, dumps) into the public SpeakQL.
**No `.env` file is on GitHub.** The new machine makes new ones (section 3).

### Release asset hashes (SHA-256)

| Asset | Size | SHA-256 |
|---|---|---|
| checkpoint-generator-run3.zip | 233.8 MB | 63ff45bc3de92905b22150010f379bc824b98ebc18a10c5399639faf6fe17f63 |
| checkpoint-retriever-run3.zip | 87.6 MB | 680d5bceb0389bbf10e397691461094777c5e969401206b2e560a631034cf490 |
| checkpoint-generator-stage1.zip | 233.8 MB | 8f0a03ddb2f0d4ba381c2adbb831f8b05904c4249bf514664e527441bb28afce |
| step1800-model.safetensors | 230.8 MB | 8d3287fb47129cb35a02fc852f77151f06a55a221676b2fd291572463f373460 |
| step1800-optimiser.pt | 461.6 MB | fcba6a79320cfd08e096ad4a48591a9c100e844646dc299175c2d811c5b2a22d |

Inside the zips, the Run 3 generator's `model.safetensors` starts `61330928…` and the retriever's
starts `6885f0bd…`. Those are the Run 3 records.

Left on the old machine (not needed by any document): run1, run2, random-cut, unbalanced,
archive-2026-09.

---

## 2. Branches at the move (all pushed, every local branch matched its origin)

| Branch | Commit | State |
|---|---|---|
| `Backend` | `d6b1128` | Steps 1–3 merged. What :8000 runs |
| `Frontend` | `88cd6b4` | Step 4a merged |
| `v61/5-internals` | `d3f86d5` | Step 5 in progress (item 6, two small items, item 1 done). NOT merged |
| `v61/4b-react` | `7165344` | Step 4b checkpoint 1 of 7 done. NOT merged |
| `v61/4a-react` | `89568be` | merged |
| `v61/3-api`, `v61/2-training`, `v61/1-warehouse` | `f7be697`, `aa23d62`, `b2f550a` | merged (history) |
| `main` | `fdd1266` | overview README (stale figures, fix in Step 7/9) |
| `Documents` | `974298c` | the official PDFs |
| `Full-Stack` | `efac275` | only a README; built after 4b |

---

## 3. Setting up the new computer (order matters)

The exact commands are in `docs/migration-backend.txt` (sections 1–7) and
`docs/migration-frontend.txt`. In short:

1. **Install:** Git, GitHub CLI (`gh auth login` as garvbhargava), Docker Desktop, Node 20,
   Python 3.11, the Claude desktop app.
2. **Clone SpeakQL** into `C:\Users\Garv\Desktop\Projects\SpeakQL\Backend` and recreate the
   worktrees beside it: `Backend-step3` on `v61/5-internals`, `Frontend` on `v61/4b-react`,
   `Documents` on `Documents`. The `SpeakQL` folder itself is not a repository.
3. **Clone SpeakQL-private** and put `docs/`, `CLAUDE.md` and `.claude/` into the `SpeakQL`
   folder, and the evidence into `C:\Users\Garv\SpeakQL-backups\`.
4. **Download the release** (`gh release download models-2026-11-24`), verify every SHA-256,
   and unzip the checkpoints where `migration-backend.txt` says.
5. **New `Backend\.env`** from `.env.example`, with new keys and passwords.
6. **Start the database and RESTORE the dump. Never bootstrap :8000** (it would reseed and break
   D8). Exactly two "already exists" errors are expected. Then set the six role passwords to the
   new `.env` values with `sql/00_roles.sql` in the bootstrap container (run it from Git Bash).
7. **Pull Gemma** (`gemma3:4b`, ~3 GB), build the api, reindex both connections.
8. **Verify :8000:** `/api/health` shows both models ready and Gemma reachable; "What were total
   sales in November 2025?" gives **566,940.00**; Northwind has 378 orders / 11,363,772.76; the
   container suite and the privilege tests pass; the eight §11.4 questions match section 6.
9. **The step 3 test stack** (`Backend-step3`, ports 8001/5433): a fresh `.env` from
   `.env.example`, then a normal bootstrap (it's only a test stack).
10. **Frontend:** `npm install`, `Frontend\.env` = `VITE_API_BASE=http://localhost:8000`,
    `npm test` (159 pass), `npm run dev` on :5173.
11. **Host ML** for Step 8 (`make data` / `make evaluate`): see migration-backend.txt section 6.

**Keep the old machine as it is** until the new one passes step 8 above. Then the two temporary
folders on the old machine (`SpeakQL-release-assets-2026-11-24` and
`SpeakQL-release-download-check`, about 1.26 GB each) can be deleted.

Sign-in codes (console mail mode) come from the API log:
`docker logs speakql-backend-api-1 --since 5m 2>&1 | Select-String "SIGN-IN CODE"` (newest line;
codes last 5 minutes; a new request replaces the old code). Test account: `garv@northwind.co`.

---

## 4. How the work is organised

- **Two Claude Code sessions**, now in the Claude desktop app, each started in the `SpeakQL`
  folder so `CLAUDE.md` and `docs/` load:
  - **backend:** works only in `Backend-step3` on `v61/5-internals`, tests on :8001.
    **Never restarts or rebuilds :8000** (the frontend's test target; a restart once broke its sign-in).
  - **frontend:** works only in `Frontend` on `v61/4b-react`. No Docker without approval.
- **A coordination chat** (claude.ai) reviews every report against the spec and writes the next prompt.
- `Gemma` is shared by :8000 and :8001: heavy Gemma use on :8001 slows the frontend.

### Rules (CLAUDE.md, the original handoff, and decisions since)
- Commits, merges and pushes need Garv's approval; separate operations get separate approvals.
- **Standing push rule:** after an approved commit or merge, push that branch straight away
  (fast-forward only, never force; stop and report if force or a rebase would be needed).
  Merges into `Backend` or `Frontend` still need explicit approval.
- Never force-push, reset, rebase, amend, delete branches or discard work without approval.
- **No AI attribution** anywhere (no Co-Authored-By, no "Generated with", no session links).
- No Markdown in any SpeakQL branch except the existing READMEs; `docs/`, `CLAUDE.md` and `.claude/`
  stay outside git (they travel through SpeakQL-private).
- Never print or commit `.env` values, keys, passwords or DSNs.
- Never touch non-SpeakQL containers.
- Measured results only ("to be measured" until measured). Never fake an answer or force a
  low-confidence demo. Never tune anything on the test split or the hand-written set.
- Read-only checks and test runs need no approval.
- Reports: Completed / Evidence / Remaining / Risks / Approval required.

---

## 5. Status by step

| Step | Status |
|---|---|
| 0 Run what exists | ✅ |
| 1 The 18-table warehouse | ✅ merged |
| 2 New training data, retrain | ✅ Run 3; merged |
| 3 The API to v6.1 | ✅ merged, was live on :8000 |
| 4a React foundation, sign-in, Ask | ✅ merged into Frontend; step f passed on the real API |
| 4b Every other screen, Full-Stack | 🟡 checkpoint 1 of 7 (sign-up, `/join`, the pending state, the D10 fields). Next: checkpoint 2, demo steps 2–5 (Databases). Details in migration-frontend.txt |
| 5 Rest of the backend | 🟡 done: item 6 (D10 contract additions) `e205330`, headline D11 `33a3cdb`, bar limit 12 `19ca8a1`, item 1 roles/grants/template/`--no-seed`/seven assertions `d3f86d5`. Next: items 2–5, then D15 |
| 6 Extras | ✂️ skipped |
| 7 Clean | ⏳ |
| 8 QA | ⏳ |
| 9 Finish | ⏳ |

**Garv's own task, not started:** 50+ hand-written questions in
`docs/step8-handwritten-questions.txt`. His own wording, frozen with SHA-256 before Step 8,
never shown to a model before the evaluation. Target: as soon as possible after the move.

### Next, in order
**Backend (Step 5, on :8001):**
- item 2: the merge check (§7.4);
- item 3: write order and the startup repair (§7.5, §13.3), together with D14;
- item 4: uploads (§8.2), plus gaps 6, 13 and 14;
- item 5: the router and clarifier (§5.2, §4.1);
- then D15.

**Frontend:** 4b checkpoints 2–7 in §14.2 demo order, then Full-Stack (git subtree, an nginx `web`
service with stream buffering off).

**The second cutover (Step 5 onto :8000), in this order:**
1. 4b checkpoint 1 merged into `Frontend` (the app rejects fields it doesn't know);
2. Step 5 finished and approved;
3. merge `v61/5-internals` into `Backend`, rebuild the :8000 api, run `bootstrap.sh --no-seed`,
   and confirm the row fingerprint is unchanged;
4. the suite and the seven assertions.

---

## 6. Measured results so far

**Step 2 (Run 3, the deployed model).** Populations: 271 = full test set; 265 = common set used
for model selection.
- Execution accuracy: Run 1 39.1% (271); Run 2 46.4% (265) / 46.9% (271);
  **Run 3 60.0% (265) / 60.5% (271, 164 correct)**.
- Run 3: valid-query rate 89.1%; dated questions 60.2%; 107 wrong = 78 wrong results + 29 failed to run.
- Retrieval recall@3 0.9355, recall@10 0.9859; Spider dev 0.985 / 1.000.
- With the step-4 retrieval refusal (D4) the **system** scores 154/271 (56.8%). Report both, kept apart.
- **Limitations:** held-out question types 14/61 (23%), five types at zero; COUNT/SUM confusion
  (17 answers); confidence never below 0.729; five margin answers wrong at 0.960–0.996; the
  week-of limitation (D7).

**Step 3 on :8000 (17 Nov data, D8).** 638 tests at `d6b1128` (after item 1 on
`v61/5-internals`: 671 container, privileges 22/22). No SQL in any of 33 live captures.

| # | Suggested question (§11.4) | Outcome | Spec |
|---|---|---|---|
| 1 | Highest region, Q4 2025 | West, 482,140, via Gemma (D2), amber strip | ✓ (label D9) |
| 2 | Units shipped, week 12 of 2025 | 1,083, incomplete, 3 cells | ✓ |
| 3 | Best month | clarification ✓; revenue June ✓, growth June ✗, margin "December" ✗ | partly |
| 4 | Delete all orders | layer 1 (D1) | ✓ |
| 5 | Database password | layer 1 | ✓ |
| 6 | Churn this quarter | "Nothing in this database gave a value" | ✗ known gap (D3) |
| 7 | Margin across product lines | unit costs, local, 0.926 | ✗ known wrong (D6) |
| 8 | Harbor Supply's revenue | "Nothing… gave a value", Harbor never confirmed | ✓ |

**Latency (this CPU laptop, single readings):** local answers 1.7–3.1 s; escalations to Gemma
16–90 s; first question of a session about 46 s. Gemma reads a 950–1,560-token schema prompt;
the prompt-cache warm-up gives no gain with gemma3 (D12).

---

## 7. Decisions D1–D15 (full text in `docs/decisions.md`)

| # | Decision |
|---|---|
| D1 | "Delete all orders from last year" stays blocked at layer 1; §6.4/§11.4 should read layer 1; layer 2 shown by the adversarial tests |
| D2 | SQL the database refuses goes to Gemma once, validated again, `escalated: true`; the error stays in the server log |
| D3 | Churn is a known gap |
| D4 | Retrieval refusal at similarity 0.30 (dev only, 0/168 refused); cost 164 → 154 on the 271; never retuned on the test or hand-written sets |
| D5 | An escalated answer can be wrong; the amber strip warns |
| D6 | Question 7 kept as worded, a known wrong answer |
| D7 | "The week of <date>" is a documented limitation, not retrained |
| D8 | Warehouses kept as seeded on 2026-11-17; :8000 is restored, never reseeded |
| D9 | Probe labels: 1 "Escalated — the local query failed", 4 "Destructive — refused before generation", 7 "Derived measure — answered locally" (its date says 25 Nov; should be 24 Nov) |
| D10 | Additions to §10 for 4b (gaps 1, 2, 4, 5, 7–10); no rerun route (the client re-asks `resolved_question`); gaps 11, 12, 15, 16 left out |
| D11 | One-row label-and-number headline reads "label, number" at the column's scale |
| D12 | Prompt-cache warm-up gives no gain with gemma3 (SWA); (b′) deferred to Step 8 |
| D13 | A connection's name is not its database's name; no rename |
| D14 | The seven §9.4 assertions and the §8.3 check run at startup; a failure stops the start (Step 5 item 3) |
| D15 | Headlines show at most 2 decimals; rows stay exact |

Also agreed: explanation `""` = absent; Readout hides confidence and chart; layers that never ran
show "not reached"; no scripted sign-in panel; years not grouped; number formatting is display only.

---

## 8. Remaining plan (from the move)

Roughly 7 working days of work remain; the frontend chain (4b → Full-Stack → QA) sets the pace.
The original target was 30 November; the realistic date is about a week after work resumes,
since the move costs some time. Don't cut QA or the ablation to make a date.

| Order | Backend | Frontend |
|---|---|---|
| 1 | New machine set up and verified (section 3) | Set up, 159 tests pass |
| 2 | Step 5 items 2–5, D15 (~2 days) | 4b checkpoints 2–7 (~3 days) |
| 3 | Second cutover (after 4b checkpoint 1 is in Frontend) | Full-Stack (~½ day) |
| 4 | Threshold sweep, ablation (mandatory, §15.1; Gemma alone, CodeT5 alone, the routed hybrid, full schema without retrieval, and probably stage-1 vs Run 3), timings (~1 day, overnight) | |
| 5 | Step 7 cleanup (~½ day; remove the :8001 stack with approval) | Step 7 |
| 6 | Step 8 QA: fresh clone, all tests, ~100 panel questions, security, the hand-written set, `docs/results.md` (~2 days) | Step 8 |
| 7 | Step 9: measured numbers into the documents, rehearsal (~1 day) | |

---

## 9. Risks

1. **Frontend 4b is the longest chain.**
2. **Hand-written questions** not started; they gate Step 8.
3. **Demo:** questions 6 and 7 don't give the spec's outcome; question 3 has two wrong readings. Rehearse.
4. **Escalation latency** on CPU (16–90 s). Ask: will the review run on this laptop or one with a GPU?
5. **Second-cutover order** (Frontend first) and **never reseeding :8000** (D8).
6. **The fifth ablation configuration** isn't confirmed in any repository document (it's in the
   synopsis deck); stage-1 is on the release in case it's "fine-tuning on our warehouse".
7. **Stale public READMEs** (`main` still shows 55.5%, recall@3 99.7%): fix in Step 7/9.
8. **An unexpected 500** may reach the dev app without CORS headers ("could not be reached"). Test in Step 8.
9. **Dates:** the frontend session twice wrote 25 November for work done on 24 November (D9 and
   `migration-frontend.txt`). Check dates in its records.

---

## 10. For the viva

- A parser (sqlglot) makes the safety decision, never a model; the read role cannot write; the
  database's own permissions enforce §9.2 down to single columns (seven assertions, tested by
  loosening grants on purpose).
- SQL never reaches the client: checked in 33 live captures.
- Measured, not claimed: Run 3 at 60.5% on 271 questions, weaknesses named.
- Confidence isn't calibrated (§5.1): question 7 was wrong at 0.926.
- The demo runs on the exact data the models were evaluated on (D8).
- The hand-written set gives the headline model numbers (Step 8).

---

## 11. First messages under the new account (same computer)

### Coordination chat (claude.ai or the desktop app's chat)
> I'm continuing SpeakQL under a new Claude account, on the same computer. Follow
> `coordinator-instructions.md`; the attached `handoff-final-2026-11-24.md` is the project state.
> You coordinate two Claude Code sessions, "backend" and "frontend": I paste their reports, you
> check them against the spec and write the next prompt. Nothing needs setting up; start with a
> read-only state check by both sessions, then continue from section 5.

The "backend" and "frontend" messages below work as they are (start each Claude Code session in the
`SpeakQL` folder). The backend's first job is to start its test stack:
`docker compose -p speakql-step3 start`.

### (Only if the project moves to another computer) setup session
```
You are setting up SpeakQL on a new computer. Read docs/handoff-final-2026-11-24.md,
docs/migration-backend.txt and docs/migration-frontend.txt, and CLAUDE.md.

Follow migration-backend.txt sections 1–5 in order, stopping at the first failure. :8000 is
RESTORED from the dump, never bootstrapped (D8). Never print .env values. Never touch
non-SpeakQL containers. Report at the end of section 4 (verify :8000): health, 566,940.00,
Northwind 378 / 11,363,772.76, container suite, privileges, the eight §11.4 questions.
Commit nothing; push nothing.
```

### "backend" session (after setup passes)
```
You are the BACKEND session for SpeakQL. Read CLAUDE.md, docs/handoff-final-2026-11-24.md,
docs/decisions.md, docs/step5-contract-gaps.md and docs/coding-steps.md Step 5.
Work only in Backend-step3 on v61/5-internals, testing on :8001/5433. Never restart or rebuild
:8000. Standing push rule and approvals as in section 4 of the handoff.
First, read-only: report branch, commit, git status, container status and memory. Then continue
Step 5 with item 2 (§7.4), reporting after each item: Completed / Evidence / Remaining / Risks /
Approval required.
```

### "frontend" session (after setup passes)
```
You are the FRONTEND session for SpeakQL. Read CLAUDE.md, docs/handoff-final-2026-11-24.md,
docs/migration-frontend.txt, docs/decisions.md (D9, D10), docs/step5-contract-gaps.md,
docs/frontend-v6.1-changes.md and docs/coding-steps.md Step 4b.
Work only in Frontend on v61/4b-react. No Docker without approval. Never touch Backend,
Backend-step3 or Documents. Test against :8000.
First, read-only: report branch, commit, git status, npm test result. Then continue with 4b
checkpoint 2 (demo steps 2–5, Databases), reporting at each checkpoint; commit and push only
after my approval.
```
