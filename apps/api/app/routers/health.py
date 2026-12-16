from fastapi import APIRouter, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.schemas import Health

router = APIRouter(tags=["health"])


@router.get("/health", responses={503: {"model": Health}})
def health(request: Request, response: Response) -> Health:
    try:
        with request.app.state.sessions() as session:
            session.execute(text("select 1"))
    except DBAPIError:
        response.status_code = 503
        return Health(status="unavailable", database="unavailable")
    return Health(status="ok", database="ok")
