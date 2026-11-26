# SpeakQL — Full-Stack

The whole project in one place: the `Backend` branch in `backend/`, the
`Frontend` branch in `frontend/`, and only what is needed to run them
together. Code is changed on `Backend` and `Frontend` and brought in here with
`git subtree`; nothing here is edited by hand except this README,
`docker-compose.yml` and `web/`.

| Service | What it is | Port |
|---|---|---|
| `web` | The React interface, built and served by nginx; `/api` is passed to `api` | 5173 |
| `api` | FastAPI: the twelve-step pipeline and the §10 API | 8000 |
| `db` | PostgreSQL 15: the application's data and the two seeded warehouses | 5432 |
| `llm` | Gemma (`gemma3:4b`) under Ollama | 11434 |

## What you need

- Docker Desktop. Its virtual machine needs room for Gemma, which uses about
  4 GB of memory while it runs; the project laptop gives Docker 7.6 GB.
- Free disk for the images, the Python packages and Gemma (about 3 GB on its
  own).
- The two trained model checkpoints, if you want the full system (step 3).

## Start it

Commands are for Windows PowerShell; on macOS or Linux use `cp` for `copy`.

**1. Get the code.**

```bash
git clone -b Full-Stack https://github.com/garvbhargava/SpeakQL.git
cd SpeakQL
```

**2. Configure.** Copy the example settings, then open `backend\.env` and
replace `SECRET_KEY` and `ENCRYPTION_KEY` with two different long random
strings. The other values work as they are for a local run.

```bash
copy backend\.env.example backend\.env
```

**3. The models (optional but recommended).** The trained checkpoints are not
in git. Copy them into `backend\ml\checkpoints\retriever` and
`backend\ml\checkpoints\generator`, or train them (see `backend\README.md`,
"Reproducing"; it takes hours on a CPU). Without them SpeakQL still runs,
with lexical retrieval and Gemma writing every query, which is slower and
less accurate.

**4. Start everything.** The first build downloads the images and the Python
packages and takes a while.

```bash
docker compose --profile local-llm up -d --build
```

**5. Fetch Gemma, once** (about 3 GB):

```bash
docker compose exec llm ollama pull gemma3:4b
```

**6. Create the databases, roles and the two demo companies, once:**

```bash
docker compose --profile setup run --rm bootstrap
```

**7. Open the interface** at `http://localhost:5173` and sign in as
`garv@northwind.co`, the owner of Northwind Group. There is no password: the
six-digit sign-in code is printed in the API's log.

```bash
docker compose logs api | Select-String "SIGN-IN CODE"
```

(`docker compose logs api | grep "SIGN-IN CODE"` on macOS or Linux.) A second
company, Harbor Supply, signs in as `owner@harborsupply.co`; each company sees
only its own warehouse.

## Check it

| Command | What it shows |
|---|---|
| `curl http://localhost:8000/api/health` | Each database role, and which models are loaded |
| `http://localhost:8000/docs` | The API's own documentation |
| `docker compose exec api pytest` | The backend test suite |
| `docker compose exec api pytest tests/test_privileges.py -v` | The database permission assertions |

The interface's tests run from `frontend\` with `npm install` and `npm test`
(Node 20).

## If a port is taken

Every published port can be moved by setting a variable in the same window
before step 4, for example `$env:WEB_PORT = "5174"` (`export WEB_PORT=5174`
on macOS or Linux): `WEB_PORT`, `API_PORT`, `DB_PORT` and `LLM_PORT`.

## Stop it

```bash
docker compose --profile local-llm down
```

This keeps the data. `docker compose down -v` also deletes the database and
Gemma's download.

## More

- `backend/README.md`: the pipeline, the safety layers, the two models and
  every measured number.
- `frontend/README.md`: the interface, its screens and its tests.
- The specifications are on the `Documents` branch.
