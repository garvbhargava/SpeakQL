<div align="center">

# SpeakQL

**A natural-language analytics copilot for a company's own warehouse.**

Ask a question in plain English. Get back a number, a chart, and an
explanation naming the columns it came from. The validated read-only SQL
behind it is logged for measurement, not shown.

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![CodeT5](https://img.shields.io/badge/generator-CodeT5-E3A55C)](https://huggingface.co/Salesforce/codet5-small)
[![Gemma](https://img.shields.io/badge/LLM-gemma3%3A4b-4A9EFF)](https://ollama.com/library/gemma3)
[![Validator](https://img.shields.io/badge/validator-sqlglot-8A2BE2)](https://github.com/tobymao/sqlglot)

</div>

---

## Table of contents

- [What it is](#what-it-is)
- [How it works](#how-it-works)
- [What makes it safe](#what-makes-it-safe)
- [Repository layout](#repository-layout)
- [Branches](#branches)
- [Quick start](#quick-start)
- [Status](#status)
- [Documentation](#documentation)

---

## What it is

Enterprise decisions run on data held in relational warehouses, but querying
that data requires SQL — so business teams depend on a small pool of analysts
for routine reporting. Each ad-hoc request costs an analyst 2–4 hours and waits
1–2 days in a queue.

SpeakQL removes that queue for routine questions. A person types what they want
to know; the system finds the tables the question is about, writes the SQL,
refuses anything that is not a single read-only `SELECT`, runs it under a
database account that can only read, and answers with the number, a chart and
a plain-English explanation naming the columns it came from. The SQL is kept in
the query log, where accuracy is measured, and is not shown to the person
asking.

When it cannot answer, it says so. When a question is ambiguous, it asks back
once. When the data is short, it marks the missing cells and lets the right
person fill them where they stand.

---

## How it works

```
 question
    │
    ▼
 intent gatekeeper ──── credentials? destruction? injection? ──► refused, no SQL exists
    │
    ▼
 schema retrieval ───── MiniLM bi-encoder + FAISS ───────────► only the relevant tables
    │
    ▼
 SQL generation ─────── CodeT5 (fine-tuned) · Gemma fallback ► candidate + confidence
    │
    ▼
 AST validation ─────── sqlglot, never a model ──────────────► single read-only SELECT?
    │
    ▼
 routing ────────────── ≥ 0.63 keep · 0.47–0.63 ask back once · below: Gemma, validated again
    │
    ▼
 execution ──────────── read-only role · read-only transaction · 10 s timeout
    │
    ▼
 answer · chart · explanation              and one query_log row, on every path
```

Two models are fine-tuned in-house, on a CPU, and **measured rather than
described**:

| | Model | Job | Measured |
|---|---|---|---|
| **A** | MiniLM bi-encoder, 22M parameters | Find the tables a question is about | every needed table in the top 3 for **92.2%** of held-out warehouse questions (with join paths), up from 56.1% off the shelf; 97.7% on Spider databases it has never seen |
| **B** | CodeT5-small, 60M parameters | Write the SQL | **60.5%** execution accuracy on 271 held-out questions (71.4% on new wordings, 23.0% on question types it never saw); 3.7% with Spider training alone |

What SpeakQL serves, CodeT5 with Gemma behind it, answers **60.9%** of the
same questions correctly; Gemma alone answers 25.5%. On the project laptop,
CPU only, the rows of a local answer arrive in about 1.3 s and the full answer
with its explanation in about 10.5 s (medians). Every figure, what it was
measured on and the file it comes from are in
[the Backend README](https://github.com/garvbhargava/SpeakQL/blob/Backend/README.md#the-two-models).

Both are optional at runtime: with no checkpoint the pipeline retrieves
lexically and generates with Gemma, which is the off-the-shelf baseline the
comparison is measured against.

**Gemma** (`gemma3:4b`, open-weight, running locally under Ollama) is the
fallback generator, used when CodeT5's statement is refused or not confident
enough, and it writes the explanation.

> **Gemma generates and explains. sqlglot decides.**
> Whether a statement may run is decided by a deterministic parser, identically
> whether the SQL came from CodeT5, from Gemma, or from a person typing it by
> hand. A parser can be read and tested; a model can only be sampled.

---

## What makes it safe

**Four independent safety layers.** Any one of them refusing is enough.

| Layer | Where | Catches |
|:---:|---|---|
| 1 | Intent gatekeeper, **before** generation | Questions asking for credentials or destruction |
| 2 | AST validator, after generation | Anything that is not one read-only `SELECT` over permitted tables |
| 3 | The database role itself | Any write, even if both layers above were wrong |
| 4 | Edit validator, on the write path | A correction not scoped to one row by primary key |

**Tenant isolation is structural.** A company is identified by its email
domain. A free-mail signup gets a *personal workspace* whose domain is stored as
`NULL` — and a `NULL` never equals anything, so it can never be matched by
domain resolution. Two people on `gmail.com` get two separate tenants.

**Two axes of permission.** A *product role* (owner or member) says who you are
in your company. A *database role* (analyst or viewer) sits on each grant and
says what you may do with one database. The same person can be an analyst on
Sales and a viewer on Support.

**Corrections without contamination.** An owner's correction writes the real
table immediately. A member's goes into their own overlay: their answers use it
at once, nobody else's change, and the owner merges it. A merge whose row moved
in the meantime is refused rather than applied — that was a real data-loss bug,
caught and fixed.

---

## Repository layout

Each part lives in its own branch. `Backend` and `Frontend` keep their code at
the top of the branch, each with its own README. `Full-Stack` holds both, side
by side:

```
SpeakQL/                (the Full-Stack branch)
├── backend/            ← the Backend branch    · API, database, safety layers, models
│   ├── app · api · auth · core · db · logs · sql · ml · scripts · tests
│   └── README.md
├── frontend/           ← the Frontend branch   · the interface
│   ├── src/                React 18 · Vite · Tailwind CSS, calling the real API
│   ├── explorations/       design history, including the approved mockup
│   └── README.md
├── web/                the interface built and served by nginx, /api passed to the API
├── docker-compose.yml  everything, with one `docker compose up`
├── .gitattributes
├── .gitignore
└── README.md
```

---

## Branches

| Branch | Contents | Its README |
|---|---|---|
| [`main`](https://github.com/garvbhargava/SpeakQL/tree/main) | This overview | — |
| [`Backend`](https://github.com/garvbhargava/SpeakQL/tree/Backend) | API, database layer, the four safety layers, model interfaces | [`README.md`](https://github.com/garvbhargava/SpeakQL/blob/Backend/README.md) |
| [`Frontend`](https://github.com/garvbhargava/SpeakQL/tree/Frontend) | The interface — React 18, Vite and Tailwind CSS, both roles, every answer from the real API | [`README.md`](https://github.com/garvbhargava/SpeakQL/blob/Frontend/README.md) |
| [`Full-Stack`](https://github.com/garvbhargava/SpeakQL/tree/Full-Stack) | Backend and frontend wired together, one `docker compose up` | root and both folders |
| [`Documents`](https://github.com/garvbhargava/SpeakQL/tree/Documents) | The specification PDFs; Backend Specification v6.1 is the one to build from | [Documentation](#documentation) |

Each branch is **self-contained**: check out `Backend` and you have a complete,
runnable API with its own tests; check out `Frontend` and you have the complete
interface. `Full-Stack` is where they meet.

---

## Quick start

The whole project runs from the `Full-Stack` branch with Docker:

```bash
git clone -b Full-Stack https://github.com/garvbhargava/SpeakQL.git
cd SpeakQL
```

Then follow [the Full-Stack README](https://github.com/garvbhargava/SpeakQL/blob/Full-Stack/README.md):
one `docker compose up` starts the database, the API, Gemma and the
interface on `http://localhost:5173`. The API's own documentation is at
`http://localhost:8000/docs`.

The two trained models are not in git. Train them (instructions in the
Backend README) or copy them into `backend/ml/checkpoints/`; without them
SpeakQL runs with Gemma alone.

---

## Status

The build followed a ten-week plan; weeks 1–7 were the mid-term, weeks 8–10
the end-term.

| Branch | State |
|---|---|
| `Backend` | ✅ Built to Backend Specification v6.1: the twelve-step pipeline, four safety layers, per-database engines, corrections and merges, uploads into hosted databases, the answer stream, both models trained in-house, and the measured evaluation |
| `Frontend` | ✅ The React interface: sign-in, Ask with the live pipeline steps, corrections, Databases, People and Merge requests, all from the real API |
| `Full-Stack` | ✅ Both together, with one `docker compose up` |
| `Documents` | ✅ Backend Specification v6.1, Complete Logic and the Frontend Specification |

**Not built, by design:** voice input, CSV and report export, and the merge
mail digests, which the specification lists as optional extras.

---

## Documentation

The `Documents` branch holds the specifications. **Build from Backend
Specification v6.1**; where any other document disagrees with it, v6.1 is
right.

| Document | What it covers | Status |
|---|---|---|
| **Backend Specification v6.1** | Architecture, roles, the 12-step pipeline, safety layers, corrections, the API contract (§10), the seeded warehouses (§11.4), tests and the demo script (§14), build order and the work list from the Backend branch (§15) | Source of truth, 17 November 2026. Its appendix records why each change from v6 was made and how it was tested |
| **Complete Logic** | How every part of the system decides what it decides, with six worked traces and the viva answers | Rewritten for v6.1 |
| **Frontend Specification** | The design system, every screen, and the test matrix | Opens with a v6.1 change list; every page it touches is marked |
| **Backend Plan** · Revision 5 | The design the Backend branch was built to | Superseded by v6.1, kept as a record |

Reading order: Complete Logic first, then the Backend Specification for
backend work or the Frontend Specification (change list first) for interface
work.

---

<div align="center">
<sub>Built for the MCA minor project, 2026–27.</sub>
</div>
