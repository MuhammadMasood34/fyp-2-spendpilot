"""Users and the organizations they belong to. These run before app.org_id is set."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import act_as
from app.models import Membership, Organization, User


@dataclass(frozen=True)
class Person:
    id: UUID
    name: str
    email: str


@dataclass(frozen=True)
class Seat:
    """One person's place in one organization."""

    org_id: UUID
    base_currency: str
    timezone: str
    role: str


def identify(
    session: Session, auth_id: UUID, org_id: UUID | None = None
) -> tuple[Person, Seat | None] | None:
    """Find the caller and their membership, and tell row-level security, in one trip.

    The statements are sent together but run in order, each seeing only what the settings before it
    allow. Postgres sets app.org_id itself, and only from a membership row it found, so naming
    someone else's organization leaves it empty.
    """
    raw: psycopg.Connection[Any] = session.connection().connection.driver_connection  # type: ignore[assignment]
    values = {"auth": auth_id, "org": org_id}
    me = "nullif(current_setting('app.user_id', true), '')::uuid"
    with raw.cursor() as settings, raw.cursor(row_factory=dict_row) as found:
        with raw.pipeline():
            settings.execute("select set_config('app.auth_id', %(auth)s::uuid::text, true)", values)
            settings.execute(
                """select set_config('app.user_id', coalesce(
                    (select id::text from users where auth_id = %(auth)s), ''), true)""",
                values,
            )
            settings.execute(
                f"""select set_config('app.org_id', coalesce(
                    (select org_id::text from memberships
                     where org_id = %(org)s::uuid and user_id = {me}), ''), true)""",  # noqa: S608
                values,
            )
            found.execute(
                """select u.id, u.name, u.email, o.id as org_id, o.base_currency, o.timezone, m.role
                   from users u
                   left join memberships m on m.user_id = u.id and m.org_id = %(org)s::uuid
                   left join organizations o on o.id = m.org_id
                   where u.auth_id = %(auth)s""",
                values,
            )
        # Reading inside the pipeline would cost one more trip.
        row = found.fetchone()
    if row is None:
        return None
    person = Person(id=row["id"], name=row["name"], email=row["email"])
    if row["org_id"] is None:
        return person, None
    return person, Seat(row["org_id"], row["base_currency"], row["timezone"], row["role"])


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def remember(self, auth_id: UUID, email: str, name: str) -> User:
        """Find the user, adding them on their first request."""
        find = select(User).where(User.auth_id == auth_id)
        user = self._session.scalar(find)
        if user is None:
            self._session.execute(
                insert(User)
                .values(auth_id=auth_id, email=email, name=name)
                .on_conflict_do_nothing(index_elements=["auth_id"])
            )
            user = self._session.scalars(find).one()
        if user.email != email:
            user.email = email
            self._session.flush()
        return user


class OrganizationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def membership(self, org_id: UUID, user_id: UUID) -> tuple[Organization, str] | None:
        row = self._session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Organization.id == org_id, Membership.user_id == user_id)
        ).one_or_none()
        return None if row is None else (row[0], row[1])

    def current(self, org_id: UUID) -> Organization | None:
        return self._session.scalar(select(Organization).where(Organization.id == org_id))

    def belonging_to(self, user_id: UUID) -> Sequence[tuple[Organization, str]]:
        rows = self._session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at, Organization.id)
        )
        return [(row[0], row[1]) for row in rows]

    def create(
        self, *, name: str, base_currency: str, timezone: str, owner_id: UUID
    ) -> Organization:
        """Add an organization and its first owner, then act inside it."""
        organization = Organization(
            id=uuid4(), name=name, base_currency=base_currency, timezone=timezone
        )
        act_as(self._session, org_id=organization.id)
        self._session.add(organization)
        self._session.flush()
        self.add_member(organization.id, owner_id, "owner")
        return organization

    def add_member(self, org_id: UUID, user_id: UUID, role: str) -> Membership:
        membership = Membership(org_id=org_id, user_id=user_id, role=role)
        self._session.add(membership)
        self._session.flush()
        return membership

    def has_member_with_email(self, org_id: UUID, email: str) -> bool:
        return (
            self._session.scalar(
                select(User.id)
                .join(Membership, Membership.user_id == User.id)
                .where(Membership.org_id == org_id, User.email == email)
                .limit(1)
            )
            is not None
        )
