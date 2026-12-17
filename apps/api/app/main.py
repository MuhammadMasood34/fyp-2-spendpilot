"""The API. Start it with: uvicorn app.main:create_app --factory"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.auth import TokenVerifier
from app.config import Settings, load_settings
from app.db import check_database, make_engine, make_sessions
from app.errors import ErrorBody, install_error_handlers
from app.jobs import ReadingQueue
from app.routers import clients, documents, health, invitations, people, projects, receipts
from app.storage import Storage

VARIABLE = "DATABASE_URL"


def _operation_id(route: APIRoute) -> str:
    return route.name


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine = make_engine(settings.database_url.get_secret_value(), variable=VARIABLE)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        check_database(engine, VARIABLE)
        yield
        app.state.storage.close()
        engine.dispose()

    app = FastAPI(
        title="SpendPilot",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
    )
    app.state.sessions = make_sessions(engine)
    app.state.storage = Storage(
        settings.supabase_url, settings.supabase_secret_key.get_secret_value()
    )
    app.state.reading = ReadingQueue()
    app.state.verifier = TokenVerifier(settings.token_issuer)

    install_error_handlers(app)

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
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-Org-Id", "Idempotency-Key"],
        expose_headers=["Idempotent-Replay"],
    )

    app.include_router(health.router)
    v1 = APIRouter(
        prefix="/v1",
        responses={
            status: {"model": ErrorBody} for status in (401, 403, 404, 409, 410, 422, 429, 500, 503)
        },
    )
    for part in (people, clients, projects, invitations, documents, receipts):
        v1.include_router(part.router)
    app.include_router(v1)
    return app
