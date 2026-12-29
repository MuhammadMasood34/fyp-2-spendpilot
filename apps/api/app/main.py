"""The API. Start it with: uvicorn app.main:create_app --factory"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.auth import TokenVerifier
from app.config import Settings, deployment_user_ids, load_settings
from app.db import check_database, make_engine, make_sessions
from app.domain.statement import MAX_BYTES
from app.errors import ErrorBody, install_error_handlers, respond
from app.fx import rate_finder
from app.jobs import ReadingQueue
from app.routers import (
    approvals,
    bank,
    clients,
    documents,
    export,
    finder,
    health,
    invitations,
    mail,
    matches,
    overview,
    people,
    projects,
    receipts,
    rules,
    sample,
    simple,
    splits,
    statements,
)
from app.sample_people import sign_ins
from app.storage import Storage

VARIABLE = "DATABASE_URL"
# A bank statement, with room for the rest of the request.
MAX_BODY_BYTES = MAX_BYTES + 100_000


def _operation_id(route: APIRoute) -> str:
    return route.name


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    allowed_user_ids = deployment_user_ids(settings.deployment_user_ids_file)
    engine = make_engine(settings.database_url.get_secret_value(), variable=VARIABLE)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        check_database(engine, VARIABLE)
        yield
        app.state.storage.close()
        if app.state.sign_ins is not None:
            app.state.sign_ins.close()
        engine.dispose()

    app = FastAPI(
        title="SpendPilot",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
    )
    app.state.sessions = make_sessions(engine)
    app.state.storage = Storage(
        settings.supabase_url,
        settings.supabase_secret_key.get_secret_value(),
        settings.storage_link_base,
    )
    app.state.reading = ReadingQueue()
    app.state.rates = rate_finder(settings.fx_rates_url)
    app.state.verifier = TokenVerifier(settings.token_issuer)
    app.state.sign_up_file = settings.sign_up_emails_file
    app.state.mail_address = settings.mail_address
    app.state.deployment_user_ids = allowed_user_ids
    app.state.sign_ins = sign_ins(
        settings.supabase_url,
        settings.supabase_secret_key.get_secret_value(),
        settings.sample_login_password,
    )

    install_error_handlers(app)

    @app.middleware("http")
    async def limit_size(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse a large body before reading it. Receipts go to storage, not through here."""
        length = request.headers.get("Content-Length", "0")
        if "Transfer-Encoding" in request.headers or not length.isdigit():
            return respond(411, "no_length", "The request didn't say how large it is.")
        if int(length) > MAX_BODY_BYTES:
            return respond(413, "too_large", "This file is larger than 5 MB. Use a smaller one.")
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "PATCH", "PUT"],
        allow_headers=["Authorization", "Content-Type", "X-Org-Id", "Idempotency-Key"],
        expose_headers=["Idempotent-Replay"],
    )

    app.include_router(health.router)
    v1 = APIRouter(
        prefix="/v1",
        responses={
            status: {"model": ErrorBody}
            for status in (401, 403, 404, 409, 410, 413, 422, 429, 500, 503)
        },
    )
    for part in (
        people,
        clients,
        projects,
        invitations,
        documents,
        receipts,
        bank,
        matches,
        splits,
        rules,
        statements,
        overview,
        finder,
        sample,
        simple,
        export,
        mail,
        approvals,
    ):
        v1.include_router(part.router)
    app.include_router(v1)
    return app
