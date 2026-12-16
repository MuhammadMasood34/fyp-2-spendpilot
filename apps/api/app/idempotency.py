"""Lets a browser repeat a creating request safely, for example after a dropped connection."""

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Header, Response
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import IdempotencyKey
from app.repositories.tenant import database_now, lock

KEPT_FOR = timedelta(hours=24)
CREATED = 201

IdempotencyHeader = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=200,
        description="Repeat a request with the same key and body to get the first response again",
    ),
]


def create_once[T: BaseModel](
    session: Session,
    response: Response,
    *,
    key: str | None,
    endpoint: str,
    user_id: UUID,
    org_id: UUID | None,
    body: BaseModel,
    returns: type[T],
    create: Callable[[], tuple[UUID, T]],
    to_store: Callable[[T], T] = lambda result: result,
) -> T:
    """Run create() unless this key was already used, and save the key with the change.

    create() returns the organization it wrote to, because creating an organization has none
    beforehand. to_store() removes anything that must not be kept, such as an invitation token.
    """
    if key is None:
        return create()[1]

    lock(session, "idempotency", user_id, key)
    request_hash = hashlib.sha256(
        json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    now = database_now(session)

    mine = [IdempotencyKey.user_id == user_id, IdempotencyKey.key == key]
    if org_id is not None:
        mine.append(IdempotencyKey.org_id == org_id)
    else:
        mine.append(IdempotencyKey.endpoint == endpoint)
    session.execute(delete(IdempotencyKey).where(*mine, IdempotencyKey.expires_at <= now))
    saved = session.scalar(select(IdempotencyKey).where(*mine))

    if saved is not None:
        if saved.endpoint != endpoint or saved.request_hash != request_hash:
            raise ApiError(
                409,
                "key_reused",
                "This request was already sent with different details. Refresh and try again.",
            )
        response.headers["Idempotent-Replay"] = "true"
        return returns.model_validate(saved.response)

    written_to, result = create()
    session.add(
        IdempotencyKey(
            org_id=written_to,
            user_id=user_id,
            key=key,
            endpoint=endpoint,
            request_hash=request_hash,
            status_code=CREATED,
            response=to_store(result).model_dump(mode="json"),
            expires_at=now + KEPT_FOR,
        )
    )
    session.flush()
    return result
