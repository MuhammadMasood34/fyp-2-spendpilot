"""Who is asking, and for which organization. Every endpoint starts here."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import allowed_emails
from app.domain.money import Currency
from app.errors import ApiError
from app.fx import RateFinder
from app.repositories.people import (
    OrganizationRepository,
    Person,
    Seat,
    UserRepository,
    identify,
)
from app.schemas import Role

# The sample company's made-up people (app.sample_people.DOMAIN). Here too, as that imports this.
SAMPLE_LOGIN = "@northstar.example"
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
    user: Person


@dataclass(frozen=True)
class OrgCaller:
    """A signed-in person acting inside an organization they belong to."""

    session: Session
    user: Person
    org_id: UUID
    role: Role
    currency: Currency
    timezone: str
    rates: RateFinder | None = None
    is_sample: bool = False

    @property
    def sees_only(self) -> UUID | None:
        """Whose receipts this person may see: everyone's for an owner, otherwise their own."""
        return None if self.role is Role.OWNER else self.user.id


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def _identify(
    request: Request, session: Session, credentials: Credentials, org_id: UUID | None = None
) -> tuple[Person, Seat | None]:
    if credentials is None:
        raise ApiError(401, "not_signed_in", "Sign in to continue.")
    identity = request.app.state.verifier.verify(credentials.credentials)
    allowed_user_ids = request.app.state.deployment_user_ids
    if allowed_user_ids is not None and identity.auth_id not in allowed_user_ids:
        raise ApiError(
            403,
            "not_on_the_list",
            "This deployment is shared with approved accounts. Ask the owner for access.",
        )
    found = identify(session, identity.auth_id, org_id)
    if found is None or found[0].email != identity.email:
        # Their first visit, or they changed their address. Both are rare.
        allowed = allowed_emails(getattr(request.app.state, "sign_up_file", None))
        if allowed is not None and identity.email.lower() not in allowed:
            raise ApiError(
                403,
                "not_on_the_list",
                "This copy of SpendPilot is shared with a few people only. Ask the owner to add "
                "your email.",
            )
        UserRepository(session).remember(identity.auth_id, identity.email, identity.name)
        found = identify(session, identity.auth_id, org_id)
    if found is None:
        raise ApiError(401, "not_signed_in", "Your session has ended. Sign in again.")
    return found


def _caller(request: Request, session: SessionDep, credentials: Credentials) -> Caller:
    person, _ = _identify(request, session, credentials)
    return Caller(session=session, user=person)


CallerDep = Annotated[Caller, Depends(_caller)]


def _org_caller(
    request: Request,
    session: SessionDep,
    credentials: Credentials,
    x_org_id: Annotated[UUID, Header(alias="X-Org-Id", description="The organization to act in")],
) -> OrgCaller:
    person, seat = _identify(request, session, credentials, x_org_id)
    if seat is None or (
        person.email.lower().endswith(SAMPLE_LOGIN)
        and OrganizationRepository(session).newest_sample_joined(person.id) != seat.org_id
    ):
        # The same answer whether or not the organization exists. A sample login may act only in
        # the newest sample company it was added to.
        raise ApiError(403, "not_a_member", "You don't belong to that organization.")
    return OrgCaller(
        session=session,
        user=person,
        org_id=seat.org_id,
        role=Role(seat.role),
        currency=Currency(seat.base_currency),
        timezone=seat.timezone,
        # A sample company keeps its made-up rates: nothing is fetched for it.
        rates=None if seat.is_sample else request.app.state.rates,
        is_sample=seat.is_sample,
    )


OrgCallerDep = Annotated[OrgCaller, Depends(_org_caller)]


def _owner(caller: OrgCallerDep) -> OrgCaller:
    if caller.role is not Role.OWNER:
        raise ApiError(403, "no_permission", "Only an owner can do this.")
    return caller


OwnerDep = Annotated[OrgCaller, Depends(_owner)]
