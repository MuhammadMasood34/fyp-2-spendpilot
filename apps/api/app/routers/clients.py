from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app import audit
from app.context import OwnerDep
from app.errors import ApiError, not_found, stale
from app.idempotency import IdempotencyHeader, create_once
from app.models import Client
from app.repositories.work import ClientRepository
from app.schemas import ClientEdit, ClientIn, ClientOut, Page

router = APIRouter(prefix="/clients", tags=["clients"])


def _out(client: Client) -> ClientOut:
    return ClientOut(
        id=client.id,
        name=client.name,
        default_markup_bp=client.default_markup_bp,
        version=client.version,
    )


@router.get("")
def list_clients(
    caller: OwnerDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    cursor: str | None = None,
) -> Page[ClientOut]:
    rows, next_cursor = ClientRepository(caller.session, caller.org_id).page(
        limit=limit, cursor=cursor
    )
    return Page(items=[_out(row) for row in rows], next_cursor=next_cursor)


@router.post("", status_code=201)
def create_client(
    body: ClientIn, caller: OwnerDep, response: Response, idempotency_key: IdempotencyHeader = None
) -> ClientOut:
    def create() -> tuple[UUID, ClientOut]:
        client = ClientRepository(caller.session, caller.org_id).add(
            Client(name=body.name, default_markup_bp=body.default_markup_bp, version=1)
        )
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="client.created",
            entity_id=client.id,
            after=audit.snapshot(client),
        )
        return caller.org_id, _out(client)

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/clients",
        user_id=caller.user.id,
        org_id=caller.org_id,
        body=body,
        returns=ClientOut,
        create=create,
    )


@router.patch("/{client_id}")
def edit_client(client_id: UUID, body: ClientEdit, caller: OwnerDep) -> ClientOut:
    client = ClientRepository(caller.session, caller.org_id).get_for_update(client_id)
    if client is None:
        raise not_found("client")
    if client.version != body.version:
        raise stale("client")
    changes = body.model_dump(include=body.model_fields_set - {"version"})
    for name, value in changes.items():
        if value is None:
            raise ApiError(422, "invalid", "This is required.", name)
    changes = {name: value for name, value in changes.items() if getattr(client, name) != value}
    if changes:
        before = audit.snapshot(client)
        for name, value in changes.items():
            setattr(client, name, value)
        client.version += 1
        caller.session.flush()
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="client.updated",
            entity_id=client.id,
            before=before,
            after=audit.snapshot(client),
        )
    return _out(client)
