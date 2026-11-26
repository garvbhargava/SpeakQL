<div align="center">

# SpeakQL — Frontend

**The interface: one console, two roles, every answer from the real API.**

[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white)](https://react.dev)
[![Vite](https://img.shields.io/badge/Vite-5-646CFF?logo=vite&logoColor=white)](https://vitejs.dev)
[![Tailwind](https://img.shields.io/badge/Tailwind%20CSS-4-38BDF8?logo=tailwindcss&logoColor=white)](https://tailwindcss.com)
[![Tests](https://img.shields.io/badge/tests-179-3FD68B)](#testing)

[`Backend`](https://github.com/garvbhargava/SpeakQL/tree/Backend) · `Frontend` · [`Full-Stack`](https://github.com/garvbhargava/SpeakQL/tree/Full-Stack) · [`main`](https://github.com/garvbhargava/SpeakQL/tree/main)

*This file is the Frontend branch's own README. The project overview for every
branch is [the README on `main`](https://github.com/garvbhargava/SpeakQL/tree/main).*

</div>

---

## Overview

The SpeakQL console, built in React 18, Vite and Tailwind CSS (Frontend
Specification §24, as changed by items A8 and A9 of the v6.1 change list). It
talks to the backend's API and nothing else: every number, row, chart and
explanation on screen comes from the real pipeline and database. There is no
mock switch; the mock in `src/api/mock.js` is imported only by the tests.

> **The interface keeps the product's promises.**
> No screen ever shows SQL: the API never sends it, and no response shape
> has a field for it. A member's pending correction looks different from a
> fact. A refusal says which layer refused and why.

---

## Running it

The backend must be running first (see the Backend branch's README). Then:

```bash
npm install
cp .env.example .env     # VITE_API_BASE=http://localhost:8000
npm run dev              # http://localhost:5173
```

Port 5173 is pinned: it is the origin the API's CORS settings allow, and the
port Full-Stack serves the interface on. On Full-Stack the interface is built
and served by nginx beside the API, with `VITE_API_BASE` empty (the same
origin), so one `docker compose up` starts everything.

| Command | What it does |
|---|---|
| `npm run dev` | Vite on port 5173 |
| `npm run build` | The production build, into `dist/` |
| `npm test` | The whole test suite (Vitest) |
| `npm run audit:colour` | Fails on any colour or size that bypasses the theme |

---

## What is in here

```
Frontend/
├── index.html
├── src/
│   ├── api/            the one way to the server: http, the answer stream, the §10 contract
│   ├── session/        sign-in state, the role guard
│   ├── screens/        sign-in, sign-up, waiting, Ask, Databases, People, Merges
│   ├── components/     the shell, the answer card, the hand-drawn SVG chart, the seal band
│   ├── hooks/          useAnswerStream: the twelve stage events, one outcome, done
│   └── styles/theme.css  the §3 design tokens, defined once
├── scripts/audit-colour.mjs
└── explorations/       design history, kept because it shows the reasoning
    ├── design/         the first pass: five separate screens
    └── mockup.html     the approved design the React screens were built from
```

---

## The screens

| Screen | Who | What it is for |
|---|---|---|
| **Sign in / sign up** | everyone | A one-time code by email, no password; a work domain joins its company, an invitation joins by link |
| **Ask** | everyone | The question, the twelve pipeline steps as they run, then the answer: headline, rows, chart, explanation and the seal (route, confidence, rows, time). A clarification is asked back once; a refusal names its layer |
| **Corrections** | members | Proposing a value for a missing or wrong cell; the member sees it as pending until an owner decides |
| **Databases** | owners | The registered databases, registering an external one, uploading a file into a new or an existing hosted database |
| **People** | owners | Who holds which database role on which database, and which tables are read-only |
| **Merge requests** | owners | The queue of members' proposed corrections: approve, reject, and a stale one that must be decided against the live value |

Not built, by design (optional extras in §15 of the Backend Specification):
voice input, CSV and report export, thread history, the activity screen and
the organisation tiles.

---

## The design system

The §3 tokens are defined once, in `src/styles/theme.css`, as Tailwind's
theme, dark first with a light ground that re-values the same names. Screens
use only those tokens. `npm run audit:colour` fails on any colour literal or
Tailwind arbitrary value anywhere else in `src/` or `index.html`.

Charts are hand-drawn SVG; there is no chart library.

---

## Testing

```bash
npm test
```

**179 tests in 13 files**, run with Vitest and Testing Library, against the
mock in `src/api/mock.js`. They cover the HTTP layer and its error envelope,
the answer stream and its event order, the §10 contract (including that no
response shape carries SQL), sign-up, the answer card and its seal, member
corrections, Databases, People and Merges.

---

## Branches

| Branch | Contents |
|---|---|
| [`main`](https://github.com/garvbhargava/SpeakQL/tree/main) | The project overview |
| [`Backend`](https://github.com/garvbhargava/SpeakQL/tree/Backend) | API, database, the four safety layers, both models |
| [`Frontend`](https://github.com/garvbhargava/SpeakQL/tree/Frontend) | **This branch**: the interface |
| [`Full-Stack`](https://github.com/garvbhargava/SpeakQL/tree/Full-Stack) | Both, run together with one `docker compose up` |
| [`Documents`](https://github.com/garvbhargava/SpeakQL/tree/Documents) | Backend Specification v6.1 · Complete Logic · Frontend Specification |

---

<div align="center">
<sub>Built for the MCA minor project, 2026–27.</sub>
</div>
