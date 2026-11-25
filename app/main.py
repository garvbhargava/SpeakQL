"""SpeakQL API entry point.

Boots, validates its configuration, opens one connection pool per database
role, and mounts the routers. Everything it owns lives on `app.state` and is
reached through `app/deps.py` — no module imports a global engine or a global
session, which is what keeps `executor.py` unable to construct a connection.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api import (
    routes_ask, routes_connections, routes_datasets, routes_merges,
    routes_misc, routes_org, schemas,
)
from app.config import Settings, load_or_exit
from app.errors import ApiError, envelope
from app.mailer import Mailer
from app.ratelimit import RateLimiter
from app.rbac import Denied
from auth import otp
from auth import routes as auth_routes
from logs import audit_log
from core import repair
from core.llm_client import LLMClient
from core.schema_retriever import EmbeddingRetriever
from core.sql_generator import CodeT5Generator
from db import assertions
from db.engines import Engines
from db.session import SessionFactory

log = logging.getLogger("speakql")

settings: Settings = load_or_exit()


@asynccontextmanager
async def lifespan(application: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    for warning in settings.warnings:
        log.warning(warning)

    engines = Engines(settings)

    application.state.settings = settings
    application.state.engines = engines
    application.state.sessions = SessionFactory(engines.meta)

    # Before any traffic (§13.3): the seven privilege assertions, or no start
    # (§9.4, D14); then the repair that makes every hosted database agree
    # with speakql_meta (§7.5, step 12). Only PostgreSQL can answer either;
    # the SQLite stand-in some unit tests use has neither roles nor hosts.
    if engines.meta.dialect.name == "postgresql":
        try:
            assertions.run(settings, engines, application.state.sessions)
        except assertions.AssertionFailed as exc:
            log.critical("%s. Not starting.", exc)
            raise
        repair.run(application.state.sessions, engines)
    application.state.mailer = Mailer(env=settings.env)
    application.state.limiter = RateLimiter(
        ask_per_hour=settings.rate_ask_per_hour,
        ask_per_org_hour=settings.rate_ask_per_org_hour,
        upload_per_org_hour=settings.rate_upload_per_org_hour,
        export_per_hour=settings.rate_export_per_hour,
        correct_per_hour=settings.rate_correct_per_person_hour,
        codes_per_address_hour=settings.rate_codes_per_address_hour,
        codes_per_ip_hour=settings.rate_codes_per_ip_hour,
        resend_cooldown_seconds=settings.otp_resend_cooldown_seconds,
    )

    # Model B, and Model A's index. Both optional: an untrained checkout
    # answers questions through Gemma and lexical retrieval, which is exactly
    # the off-the-shelf baseline the comparative study measures against.
    generator = CodeT5Generator(settings.generator_checkpoint)
    application.state.generator = generator if generator.available() else None
    retriever = EmbeddingRetriever(settings.retriever_checkpoint)
    application.state.retriever = retriever if retriever.available() else None
    log.info(
        "models: generator=%s retriever=%s",
        "codet5-small" if application.state.generator else "gemma (no checkpoint)",
        "minilm" if application.state.retriever else "lexical (no checkpoint)",
    )
    if application.state.generator is not None:
        threading.Thread(target=application.state.generator.warm, daemon=True,
                         name="speakql-warm-codet5").start()

    # The LLM is optional at boot. A backend that refused to start without a
    # 3 GB download would make the whole demo hostage to it; the explainer
    # falls back to its deterministic sentence and /api/health says so.
    client = LLMClient(mode=settings.llm_mode, model=settings.llm_model,
                       endpoint=settings.llm_endpoint)
    application.state.llm = client if client.health() else None
    # Kept even when Gemma was down at boot, so /api/health can ask again.
    application.state.llm_client = client
    if application.state.llm is not None:
        # In the background: loading 3 GB must not delay the port opening,
        # and /api/health is allowed to say "reachable" before it finishes.
        threading.Thread(target=client.warm, daemon=True,
                         name="speakql-warm-llm").start()
    if application.state.llm is None:
        log.warning(
            "%s is not reachable at %s. Questions will fail until it is; "
            "run `make up-local && make pull-model`.",
            settings.llm_model, settings.llm_endpoint,
        )

    log.info(
        "started env=%s llm=%s/%s bands=%.2f/%.2f free_email=%s",
        settings.env, settings.llm_mode, settings.llm_model,
        settings.confidence_low, settings.confidence_high, settings.free_email_mode,
    )
    try:
        yield
    finally:
        engines.dispose()
        log.info("stopped")


app = FastAPI(
    title="SpeakQL",
    description=(
        "Natural-language analytics over a company's own warehouse. "
        "Every answer is a single validated read-only SELECT."
    ),
    version="0.3.0",
    lifespan=lifespan,
    # §10: outside /api/ there is only FastAPI's own /docs and /openapi.json.
    # ReDoc and the OAuth2 redirect page are FastAPI defaults, switched off.
    redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- errors ----
# One shape for every problem (§10.7), so the interface has one place to
# render it: {"error": {"code", "message", "rule"?, "retry_after"?, ...}}.

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc, Denied) and exc.refused is not None:
        _audit_refusal(request, exc)
    if isinstance(exc, ApiError):
        body = exc.body()
    else:
        body = envelope(exc.status_code, str(exc.detail))
    # Headers are passed through: the first version dropped them, so every
    # 429 lost the Retry-After that tells a client when to come back.
    return JSONResponse(body, status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


def _audit_refusal(request: Request, exc: Denied) -> None:
    """One audit row per refused object check, with the identifier tried
    (§12.4, §14.1 "Object access").

    In a session of its own and committed here: the request's session rolled
    back when Denied propagated, and the row would have gone with it.
    """
    refused = exc.refused
    factory = getattr(request.app.state, "sessions", None)
    if factory is None:
        return
    session = factory()
    try:
        audit_log.record_refusal(
            session, action=audit_log.Action.OBJECT_ACCESS_DENIED,
            person_id=refused.person_id, org_id=refused.org_id,
            identifier=f"{refused.object_type}:{refused.identifier}",
            note=f"{request.method} {request.url.path}",
        )
        session.commit()
    except Exception:  # noqa: BLE001 - the 403 still goes out
        session.rollback()
        log.exception("could not write the audit row for a refused %s",
                      refused.object_type)
    finally:
        session.close()


@app.exception_handler(otp.LockedOut)
async def locked_out(_request: Request, exc: otp.LockedOut) -> JSONResponse:
    # Without this handler a locked address fell through to the catch-all
    # below and got a 500 -- the right refusal, reported as our fault.
    wait = max(1, int((exc.until - dt.datetime.now(dt.timezone.utc)).total_seconds()))
    return JSONResponse(
        envelope(429, str(exc), code="locked_out", retry_after=wait),
        status_code=429, headers={"Retry-After": str(wait)},
    )


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request,
                           exc: RequestValidationError) -> JSONResponse:
    """A malformed request is 400 (§10.7), naming the first field at fault.
    Only the field and the rule are echoed, never the value sent."""
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", ())[1:]) or "request"
    return JSONResponse(
        envelope(400, f"{field}: {first.get('msg', 'is not valid')}",
                 code="invalid_request"),
        status_code=400,
    )


@app.exception_handler(Exception)
async def unhandled(_request: Request, exc: Exception) -> JSONResponse:
    # Never return the exception text: it carries schema names, file paths,
    # occasionally a DSN, and a database error can quote the statement that
    # failed. Log it in full, return a sentence.
    log.exception("unhandled error", exc_info=exc)
    return JSONResponse(envelope(500, "something went wrong on our side"),
                        status_code=500)


# ---------------------------------------------------------------- routes ----

app.include_router(auth_routes.router)
app.include_router(routes_ask.router_api)
app.include_router(routes_org.router_api)
app.include_router(routes_connections.router_api)
app.include_router(routes_datasets.router_api)
app.include_router(routes_merges.router_api)
app.include_router(routes_misc.router_api)


@app.get("/api/health", tags=["meta"], response_model=schemas.HealthOut)
def health(request: Request) -> schemas.HealthOut:
    """§10.5: always 200 once the API accepts traffic (§13.3 step 13), with
    what is ready said in the body rather than in the status.

    `status` is "degraded" when a database role cannot be reached. Per-role
    detail goes to the log, not to an unauthenticated caller.
    """
    engines: Engines | None = getattr(request.app.state, "engines", None)
    databases = engines.check() if engines else {"meta": "not started"}
    healthy = all(v == "ok" for v in databases.values())
    if not healthy:
        log.warning("health: %s", databases)

    # Asked NOW, not remembered from startup: the first version reported the
    # decision made when the process booted, so a model that had gone away an
    # hour ago was still described as reachable.
    client = (getattr(request.app.state, "llm_client", None)
              or getattr(request.app.state, "llm", None))
    fallback_up = bool(client is not None and client.health())

    return schemas.HealthOut(
        status="ok" if healthy else "degraded",
        models_ready=schemas.ModelsReady(
            generator=getattr(request.app.state, "generator", None) is not None,
            retriever=getattr(request.app.state, "retriever", None) is not None,
        ),
        fallback_reachable=fallback_up,
        version=app.version,
    )
