"""Every error leaves the API as {code, message, field?}, and the message is safe to show."""

import logging
import traceback
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

log = logging.getLogger("spendpilot.api")


class ErrorBody(BaseModel):
    code: str
    message: str
    field: str | None = None


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.body = ErrorBody(code=code, message=message, field=field)


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"That {what} doesn't exist, or you can't see it.")


def stale(what: str) -> ApiError:
    return ApiError(
        409,
        "stale_version",
        f"Someone else changed this {what} while you were editing. Load the latest and try again.",
    )


# What to say for a failed field. Pydantic's own wording is written for programmers.
_FIELD_MESSAGES = {
    "missing": "This is required.",
    "string_too_short": "This can't be empty.",
    "string_too_long": "This is too long.",
    "greater_than_equal": "This is too small.",
    "less_than_equal": "This is too large.",
    "int_type": "This must be a whole number.",
    "int_from_float": "This must be a whole number.",
    "extra_forbidden": "This field isn't known.",
}


def _respond(status: int, body: ErrorBody) -> JSONResponse:
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status)


def respond(status: int, code: str, message: str) -> JSONResponse:
    """For middleware, which runs outside the handlers below."""
    return _respond(status, ErrorBody(code=code, message=message))


def _validation_body(error: RequestValidationError) -> ErrorBody:
    first: dict[str, Any] = dict(error.errors()[0])
    place = [str(part) for part in first["loc"] if part not in {"body", "query", "path", "header"}]
    if first["type"] == "value_error":
        message = str(first["ctx"]["error"])
    else:
        message = _FIELD_MESSAGES.get(first["type"], "This isn't valid.")
    return ErrorBody(code="invalid", message=message, field=".".join(place) or None)


class _HideRepeats(logging.Filter):
    """Uvicorn logs the same error again, with its text. The handler below already logged it."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.getMessage().startswith("Exception in ASGI application")


def install_error_handlers(app: FastAPI) -> None:
    logging.getLogger("uvicorn.error").addFilter(_HideRepeats())

    @app.exception_handler(ApiError)
    def api_error(_: Request, error: ApiError) -> JSONResponse:
        return _respond(error.status, error.body)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        return _respond(422, _validation_body(error))

    @app.exception_handler(HTTPException)
    def http_error(_: Request, error: HTTPException) -> JSONResponse:
        messages = {404: "There is nothing at this address.", 405: "That isn't possible here."}
        return _respond(
            error.status_code,
            ErrorBody(
                code=f"http_{error.status_code}",
                message=messages.get(error.status_code, "The request could not be handled."),
            ),
        )

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> JSONResponse:
        # Where it happened, but not the error's own text: a database error can quote the row.
        route = getattr(request.scope.get("route"), "path", "unknown")
        where = "".join(traceback.format_tb(error.__traceback__))
        log.error("Unhandled %s in %s %s\n%s", type(error).__name__, request.method, route, where)
        return _respond(
            500,
            ErrorBody(
                code="internal",
                message="Something went wrong on our side. Nothing was saved. Try again.",
            ),
        )
