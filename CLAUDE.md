# SpeakQL: instructions for Claude Code

SpeakQL turns a plain-English question into a validated, read-only SQL query over a company's own PostgreSQL warehouse, and answers with a number, a chart and a one-line explanation. It is an MCA (AI & ML) minor project at UPES Dehradun. Team: Garv Bhargava, Dhruv Chhatrawal, Kritant Poudnel. Mentor: Mr. Pankaj Dadure.

This is an existing project with working code. Continue it; do not redesign it.

## 1. Source of truth

- `docs/backend-spec-v6.1.md` is SpeakQL Backend Specification v6.1. It wins over everything else, including the current code and `Backend/README.md`.
- `docs/frontend-v6.1-changes.md` lists what changed in the Frontend Specification for v6.1.
- `docs/coding-steps.md` is the work, step by step, in order.
- The official PDFs are on the `Documents` branch. These Markdown files carry the same text. They, this file and `.claude/` live on the `Project-Notes` branch, checked out at `SpeakQL\Project-Notes` (Garv, 28 November 2026); the code branches never hold them.

Where the code disagrees with the spec, change the code. Do not invent requirements. If the spec is unclear, contradicts itself, or says nothing about what you need, stop and ask Garv. Name the section (for example §7.4) whenever you explain a change.

## 2. Branches and folders

Everything lives in one folder on Garv's laptop, `SpeakQL`, with one subfolder per branch. `SpeakQL` itself is not a git repository. `Backend` and `Frontend` keep their code at the top of the branch, so paths start with the folder: `Backend/core/validator.py`, `Frontend/src/`. Where the spec writes `backend/...` or `frontend/...`, it means these folders; only on `Full-Stack` are they real `backend/` and `frontend/` subfolders.

| Branch | Holds | Folder inside `SpeakQL` |
|---|---|---|
| `main` | The project overview (README). No code work here | none |
| `Documents` | The official PDFs. No code | `Documents` |
| `Backend` | The complete backend, at the top of the branch | `Backend` |
| `Frontend` | The complete frontend, at the top of the branch | `Frontend` |
| `Full-Stack` | The complete project: `Backend` in `backend/` and `Frontend` in `frontend/`, plus only what is needed to run them together | `Full-Stack`, created in step 4b |

- The subfolders are linked checkouts (git worktrees) of one repository. `Backend` holds the repository's data for all of them, so it is never deleted. If `SpeakQL` or a subfolder is ever moved, run `git worktree repair` from `Backend`.
- Run git, docker and npm commands inside the subfolder they belong to.
- Each subfolder stays on its own branch. The only branch change inside one is a step's own branch, created from that subfolder's branch and merged back into it. Never check out one of the five branches above in another branch's subfolder.
- Each step works on its own branch, named in `docs/coding-steps.md`: from `Backend` for backend work, from `Frontend` for interface work.
- Code is changed on `Backend` or `Frontend`, never directly on `Full-Stack`. `Full-Stack` is updated with git subtree: `git subtree merge --prefix=backend Backend` and `git subtree merge --prefix=frontend Frontend` (the first time, `git subtree add` with the same prefixes). If something breaks on `Full-Stack`, fix it on the branch it came from and bring it in again.
- A step branch is merged only after its tests pass and Garv agrees. From step 4b on, after any merge into `Backend` or `Frontend`, bring that branch into `Full-Stack` the same way, so it stays the complete project.

## 3. What exists today

`Backend` holds a working backend built to the older Revision 5 design: the 12-step pipeline, the four safety layers, per-company database engines, 218 passing test cases, and two trained models (MiniLM for retrieval, CodeT5-small for SQL). §15.2 of the spec lists exactly what changes to reach v6.1. Do not rewrite working code that §15.2 does not mention.

`Frontend` holds `mockup.html`, the approved design, which makes no API calls, and the start of the real interface: React 18 and Vite, with an API layer, session handling and design tokens. The interface is built in React, Vite and Tailwind CSS (§24 of the Frontend Specification, as changed by items A8 and A9 of `docs/frontend-v6.1-changes.md`).

## 4. Rules that never bend

1. **Stack:** FastAPI, PostgreSQL 15, the six database roles of §9.2, the 12-step pipeline of §4.
2. **API:** everything under `/api/` matches §10 exactly: methods, paths, requests, responses and errors. Outside `/api/` there is only FastAPI's own `/docs` and `/openapi.json`. Moving the API to §10 is required work (step 3), even though it breaks the old routes. Do not keep the old routes alongside the new ones.
3. **Safety:** safety rules live only in `Backend/core/validator.py` (reads) and `Backend/core/edit_validator.py` (writes). Nothing else decides whether SQL may run.
4. **No SQL to the frontend:** the generated SQL never appears in any response, stream event, error or debug output sent to a client, and never on screen. It is stored in `query_log.generated_sql` (§10.6, §12.1).
5. **Session identity:** the organisation and the connection come from the session, never from the request body (§4.3).
6. **Real system, generated data:** every answer comes from the real pipeline and database. The seeded companies are fictional and their data is generated (§11.4), but no answer is ever faked or written into a page. Mock data lives only in automated tests.
7. **No invented numbers:** accuracy, recall and timings come from real evaluation runs. Until then, write "to be measured".
8. **Frontend:** React 18, Vite and Tailwind CSS. The §3 design tokens are defined once, in Tailwind's theme, and screens use only those. Charts are hand-drawn SVG, with no chart library. Every screen gets its data through the API layer.
9. **Debugging:** read the exact error first, find where it starts, fix the root cause with the smallest correct change, and add a test. When an answer is wrong, check retrieval (which tables were found) before blaming the generator.

## 5. How to work on a step

1. **Understand.** Read the step in `docs/coding-steps.md`, the spec sections it names, and the code it touches.
2. **Plan.** Say what will change, which sections it follows, which files and tests are affected, and any risk. Then wait for Garv to say go.
3. **Implement.** Change the existing files with small, targeted edits that follow the project's conventions. Nothing outside the step.
4. **Verify.** Run the step's tests (section 6). Use only the checks the project already has, plus any the step names; do not add other tools or packages without asking. Never delete or weaken a test to make it pass: if v6.1 changes the behaviour a test checks, update the test and say which one, why, and which section requires it.
5. **Report** in the format of section 7. A step is not done while a required test fails or has not been run.

Git and file safety:

- Before changing anything, check the current branch, `git status`, uncommitted changes and recent commits. Never overwrite or discard uncommitted work.
- Commit only when Garv says so. Use small commits that name the section, for example `§7.4: check and write a merge in one conditional UPDATE`.
- Never merge, rebase, reset, force-push or rewrite history without Garv's permission.
- Never show or commit secrets: passwords, keys, `.env` contents. Edit `.env` files only if the step requires it.
- No destructive database changes and no file deletions without Garv's permission. Never run `make clean` without asking: it deletes the database volume.
- Don't run downloads or training unless the current step calls for them.

## 6. Commands

Backend, from `Backend/`. `make` is not installed in Garv's Windows PowerShell: run the matching `docker compose` command from the Makefile instead, and say so.

| Command | What it does |
|---|---|
| `make up-local` | Database, API and Gemma (in a container) |
| `make pull-model` | Downloads Gemma once (about 3 GB) |
| `make bootstrap` | Creates the databases, roles, warehouses, seed data and schema registry |
| `make test` | The whole test suite |
| `make test-privileges` | The database permission tests |
| `make demo` | Asks the running system the demo questions |
| `make logs` | Follows the API log; one-time sign-in codes appear here when mail runs in console mode |
| `make data`, `make train-retriever`, `make train-generator`, `make evaluate` | Training data, the two models, and their measured results. These run on the host |
| `make reindex` | Added in step 3: rebuilds a database's schema registry and index (§13.4) |
| `make clean` | Deletes the database volume. Ask first |

Frontend, from `Frontend/`: `npm install`, `npm run dev` (Vite on port 5173), `npm run build`, `npm test`.

## 7. Report at the end of every step

1. **What changed:** the files, what each change does, the spec sections it follows, and why.
2. **Tests:** the commands run, and what passed, failed or was skipped. Never call a test passed unless it ran and passed.
3. **Open points:** unfinished work, unresolved errors, unclear requirements, and decisions Garv must make.
4. **For the viva:** three or four plain sentences Garv can say: what was built, why it was needed, how it works, and the idea it shows.

## 8. No AI attribution

No AI attribution in commits, pull requests, source files or docs: no Co-Authored-By trailers, no "Generated with" lines, no session links. `.claude/settings.json` in `SpeakQL\Project-Notes` and Garv's own Claude Code user settings switch Claude Code's own commit and pull-request attribution off. No Markdown file goes into any branch except the README.md files already there: this file, `docs/` (including `docs/results.md` from step 8) and `.claude/` stay on the `Project-Notes` branch (`SpeakQL\Project-Notes`), never in the code branches. Don't change git config, hooks or editor settings about this unless Garv asks.
