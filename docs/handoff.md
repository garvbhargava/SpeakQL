# SpeakQL — handoff for a new Claude session

Paste this file (or attach it) at the start of a new chat in your own Claude account,
with the line: **"This is the handoff for my project SpeakQL. Read it, then help me with …"**

Written 27 November 2026; updated 28 November 2026, 18:50 IST (folder re-cloned, notes moved to the `Project-Notes` branch). Evaluation (end-semester viva): **7 December 2026**.

---

## 1. The project in one paragraph

SpeakQL turns a plain-English question into a validated, read-only SQL query over a company's
own PostgreSQL warehouse, and answers with a number, a chart, a one-line explanation and the
rows. MCA (AI & ML) minor project, UPES Dehradun. Team: Garv Bhargava, Dhruv Chhatrawal,
Kritant Poudnel. Mentor: Mr. Pankaj Dadure. Built to *SpeakQL Backend Specification v6.1*.

**Status: complete.** Built, tested, merged, documented. What remains is rehearsal and the viva.

## 2. Where everything is

**GitHub:** `github.com/garvbhargava/SpeakQL` (keep `SpeakQL-private` too: it holds the trained
model checkpoints, release `models-2026-11-24`, about 1.3 GB).

| Branch | Holds | Latest commit (28 Nov) |
|---|---|---|
| `main` | The complete project (= Full-Stack + its own README) | `fad2f51` |
| `Full-Stack` | `backend/` + `frontend/` + `docker-compose.yml` + `web/` | `bc2804e` |
| `Backend` | FastAPI backend, models' code, SQL, 713 tests | `35d277a` |
| `Frontend` | React 18 + Vite + Tailwind interface, 182 tests | `670e0a7` |
| `Documents` | The PDFs (below), plus a copy of the notes | `91ddcd1` |
| `Project-Notes` | `CLAUDE.md`, `docs/`, `Claude outputs/`, `.claude/`, the watcher scripts | latest on GitHub |

**On the laptop:** `C:\Users\Garv\Desktop\Projects\SpeakQL\` (cloned fresh on 28 November) — one
folder, one subfolder per branch (git worktrees of one repository; `Backend` holds the repository
data, never delete it): `Backend`, `Frontend`, `Full-Stack` (**the app you run**), `Documents`,
`Project-Notes` (`CLAUDE.md`, `docs\`, `.claude\`, `Claude outputs\`, `_runs\`). Files git does not
hold: the three `.env` files (`Backend\.env`, `Frontend\.env`, `Full-Stack\backend\.env`) and the
two trained models in `Full-Stack\backend\ml\checkpoints` and `Backend\ml\checkpoints` (only the
final retriever and generator; earlier training runs were not kept, the release in
`SpeakQL-private` is the off-laptop copy).

**Documents branch PDFs:** Architecture · Working Module (modules + full setup) · Presentation
Guide · QA (testing and evaluation report) · Measured Figures Addendum · Backend Plan · Backend
Specification · Complete Logic · Frontend Specification.

**Notes (`SpeakQL\Project-Notes\docs\`, branch `Project-Notes`):**
- `viva-notes.md` — the demo sheet, start-up steps, numbers to know, likely viva questions. **Read before the viva.**
- `results.md` — every measured number and what it was measured on.
- `decisions.md` — D1–D26, every departure from the spec and why (D23–D26 are the 27 Nov interface changes).
- `backend-spec-v6.1.md`, `frontend-v6.1-changes.md`, `coding-steps.md` — the spec text.
- `CLAUDE.md` (in `SpeakQL\Project-Notes\`) — the rules any Claude session must follow on this project. Open Claude Code in `SpeakQL\Project-Notes`, or point it at this file, so it reads them.

## 3. How to run it

Docker Desktop must be running ("Engine running").

```
cd C:\Users\Garv\Desktop\Projects\SpeakQL\Full-Stack
docker compose --profile local-llm up -d
```

Wait about a minute, open **http://localhost:5173**, sign in as **garv@northwind.co**
(second company: `owner@harborsupply.co`). There is no password: get the six-digit code with

```
docker compose logs api | findstr "SIGN-IN CODE"
```

and type the **last** one (valid 5 minutes; only accounts that exist get a code). Ask one warm-up
question before an audience arrives. Stop with `docker compose --profile local-llm down` (keeps
data; never `down -v`, which deletes the database).

**DBeaver** (to show the tables): connection already set up and saved, and working — host `127.0.0.1`, port
`5432`, database `northwind_dw`, user `speakql_ro` (read-only), password in
`Full-Stack\backend\.env` (`RO_PASSWORD`), DBeaver time zone set to Asia/Kolkata.

## 4. The system, briefly

- **Stack:** FastAPI (Python 3.11), PostgreSQL 15, React 18/Vite/Tailwind, nginx, Docker Compose; four containers: web :5173, api :8000, db :5432, llm :11434 (Ollama, Gemma 3 4B).
- **Models:** Model A = MiniLM (all-MiniLM-L6-v2) + FAISS, finds the tables; Model B = CodeT5-small, writes SQL with a confidence; Gemma 3 4B = fallback writer and explainer. sqlglot (a parser, not a model) decides safety.
- **12-step pipeline** per question, streamed live; **4 safety layers** (intent gatekeeper, AST validator, read-only database role, edit validator); six least-privilege database roles; one warehouse database per company; SQL never sent to the client (kept in `query_log`).
- **Data:** two fictional companies with generated data from 1 Jan 2025 — Northwind Group (B2B packaging-supplies wholesaler, 5 regions) and Harbor Supply (marine supplies); 18 warehouse tables each; 19 application tables in `speakql_meta`.

## 5. Numbers to know (all measured)

| What | Result |
|---|---|
| Team-written questions (60): SpeakQL as served | **53.3%** (Gemma alone 53.3%, CodeT5 alone 36.7%, no retrieval 11.7%, Spider-only 1.7%) |
| Synthetic test (271): served / CodeT5 / Gemma | 60.9% / 60.5% / 25.5% |
| Retrieval recall@10 (team-written) | 99.0%; every table for 59 of 60 |
| Speed (laptop CPU) | rows 1.3 s, full answer 10.5 s local; about 60 s when Gemma writes the query |
| Panel | 104 questions handled; 0 SQL leaks; cross-company requests 403 every time |
| Demo | 22 steps, 23 of 23 checks, twice; 8 of 8 suggested questions re-checked 27 Nov |
| Tests | 713 backend, 182 interface, all pass; colour audit 0 |

**Known limitation (say it first):** after "Which was our best month?", only **Highest revenue**
is right (June 2025, 691,965.72); growth and margin are wrong on both models (decision D22).
In the demo always choose Highest revenue. The first suggested question is answered by Gemma
(about 50 s, "Note: Low confidence") — expected; the answer is still West, 482,140.00.

## 6. What changed on 27 November (so the screens match the notes)

Light theme only; new sign-in page (twelve steps as an animated orbit); Ask first in the menu;
account menu at the top right; the pipeline is a rail on the right with the seal (outcome,
model, confidence, time, rows) at its foot; no Workbench/Readout switch (viewers get Readout
automatically); explanations no longer name tables; notes start with "Note:"; modern dropdowns,
upload drop area. Recorded as D23–D26; the PDFs and viva notes already match.

## 7. Pending

**For you (Garv), before 7 December:**
1. Rehearse the demo once or twice from `docs\viva-notes.md` section 2.
2. Practise the viva questions (section 4 of the viva notes); ask Claude to quiz you.
3. Prepare the project report (the PDFs on the Documents branch and `docs\results.md` are the sources).
4. On the day: Docker Desktop → `docker compose --profile local-llm up -d` → warm-up question.

**Optional clean-up (only if you choose; it deletes data):** the demo test runs left 8 databases
`demo_sales_…` / `demo_visits_…` and 4 members `priya1126…@northwind.co`. Removing them makes the
People screen and DBeaver tidier for the presentation.

**Keep:** the `SpeakQL-private` repository (the only off-laptop copy of the trained models).

**Not built (optional in the spec, say so if asked):** export, voice input, merge digests,
thread history, activity screen; external databases cannot be demonstrated on one laptop (no
public host), the refusal at the host check is shown instead.

## 8. Rules for any Claude session on this project (from CLAUDE.md)

- The spec wins; where the code differs, change the code; record any deliberate departure in `decisions.md`.
- Work on a step branch from `Backend` or `Frontend`, test, merge with `--no-ff`, then bring into `Full-Stack` with `git subtree merge --prefix=backend|frontend`, then `main`. Never edit `Full-Stack` directly.
- Never force-push, reset, rebase or rewrite history; no deletions without Garv's explicit yes; never run `make clean` / `down -v`.
- Never show or commit secrets (`.env`); never send SQL to the interface.
- Notes go on the `Project-Notes` branch only (Garv, 28 Nov), never in the code branches.
- No AI attribution in commits, PRs, files or docs; no Markdown in branches except the READMEs.
- Measured numbers only; never tune on the test or team-written sets.
- `make` is not installed on the laptop: run the matching `docker compose` command.

**How the previous sessions ran commands on the laptop:** a small PowerShell watcher,
`Project-Notes\_runs\watch.ps1`, ran job files that Claude dropped into `_runs\queue\` (logs in
`_runs\logs\`; these working folders are ignored by git). Start it with
`powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\Garv\Desktop\Projects\SpeakQL\Project-Notes\_runs\watch.ps1`
if a new session uses the same method; otherwise, run commands yourself and paste the output.
