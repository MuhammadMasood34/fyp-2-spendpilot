"""Who is asking, and for which organization. Every endpoint starts here."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import act_as
from app.domain.money import Currency
from app.errors import ApiError
from app.models import User
from app.repositories.people import OrganizationRepository, UserRepository
from app.schemas import Role

_bearer = HTTPBearer(auto_error=False, description="A Supabase access token")


def _session(request: Request) -> Iterator[Session]:
    """One transaction per request. Any error rolls everything back, audit events included."""
    with request.app.state.sessions() as session, session.begin():
        yield session


# "function" scope commits before the response is sent, so a 201 always means it was saved.
SessionDep = Annotated[Session, Depends(_session, scope="function")]


@dataclass(frozen=True)
class Caller:
    """A signed-in person, before any organization is chosen."""

    session: Session
    user: User


@dataclass(frozen=True)
class OrgCaller:
    """A signed-in person acting inside an organization they belong to."""

    session: Session
    user: User
    org_id: UUID
    role: Role
    currency: Currency


def _caller(
    request: Request,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Caller:
    if credentials is None:
        raise ApiError(401, "not_signed_in", "Sign in to continue.")
    identity = request.app.state.verifier.verify(credentials.credentials)
    act_as(session, auth_id=identity.auth_id)
    user = UserRepository(session).remember(identity.auth_id, identity.email, identity.name)
    act_as(session, user_id=user.id)
    return Caller(session=session, user=user)


CallerDep = Annotated[Caller, Depends(_caller)]


def _org_caller(
    caller: CallerDep,
    x_org_id: Annotated[UUID, Header(alias="X-Org-Id", description="The organization to act in")],
) -> OrgCaller:
    found = OrganizationRepository(caller.session).membership(x_org_id, caller.user.id)
    if found is None:
        # The same answer whether or not the organization exists.
        raise ApiError(403, "not_a_member", "You don't belong to that organization.")
    organization, role = found
    act_as(caller.session, org_id=organization.id)
    return OrgCaller(
        session=caller.session,
        user=caller.user,
        org_id=organization.id,
        role=Role(role),
        currency=Currency(organization.base_currency),
    )


OrgCallerDep = Annotated[OrgCaller, Depends(_org_caller)]


def _owner(caller: OrgCallerDep) -> OrgCaller:
    if caller.role is not Role.OWNER:
        raise ApiError(403, "no_permission", "Only an owner can do this.")
    return caller


OwnerDep = Annotated[OrgCaller, Depends(_owner)]
