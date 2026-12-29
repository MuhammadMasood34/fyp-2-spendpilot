"""The signed-in person, and creating organizations."""

from uuid import UUID

from fastapi import APIRouter, Response

from app import audit
from app.context import CallerDep
from app.idempotency import IdempotencyHeader, create_once
from app.models import Organization
from app.repositories.people import OrganizationRepository
from app.sample_people import is_sample_login, refuse_sample_login
from app.schemas import Me, OrganizationIn, OrganizationOut, Role

router = APIRouter(tags=["people"])


def organization_out(organization: Organization, role: str) -> OrganizationOut:
    return OrganizationOut.model_validate(
        {
            "id": organization.id,
            "name": organization.name,
            "base_currency": organization.base_currency,
            "timezone": organization.timezone,
            "role": role,
            "is_sample": organization.is_sample,
        }
    )


@router.get("/me")
def get_me(caller: CallerDep) -> Me:
    sample_login = is_sample_login(caller.user.email)
    organizations = OrganizationRepository(caller.session).belonging_to(
        caller.user.id, sample_login=sample_login
    )
    return Me(
        id=caller.user.id,
        name=caller.user.name,
        email=caller.user.email,
        organizations=[organization_out(item, role) for item, role in organizations],
        sample_login=sample_login,
    )


@router.post("/organizations", status_code=201)
def create_organization(
    body: OrganizationIn,
    caller: CallerDep,
    response: Response,
    idempotency_key: IdempotencyHeader = None,
) -> OrganizationOut:
    refuse_sample_login(caller.user.email)

    def create() -> tuple[UUID, OrganizationOut]:
        organization = OrganizationRepository(caller.session).create(
            name=body.name,
            base_currency=body.base_currency.value,
            timezone=body.timezone,
            owner_id=caller.user.id,
        )
        caller.session.refresh(organization)
        audit.record(
            caller.session,
            org_id=organization.id,
            actor_id=caller.user.id,
            action="organization.created",
            entity_id=organization.id,
            after=audit.snapshot(organization),
        )
        return organization.id, organization_out(organization, Role.OWNER)

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/organizations",
        user_id=caller.user.id,
        org_id=None,
        body=body,
        returns=OrganizationOut,
        create=create,
    )
