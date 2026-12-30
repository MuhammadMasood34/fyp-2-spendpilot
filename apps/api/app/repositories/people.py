"""Users and the organizations they belong to. These run before app.org_id is set."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import ColumnElement, case, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import act_as
from app.models import Membership, Organization, User

# The sample company's made-up people. When one of them is asking, nobody else is named.
SAMPLE_DOMAIN = "northstar.example"
SAMPLE_LOGIN_KEY = "sample_login"
HIDDEN_NAME = "Company owner"


def is_sample_email(email: str) -> bool:
    return email.strip().lower().endswith(f"@{SAMPLE_DOMAIN}")


def hide_real_people(session: Session) -> None:
    """For the rest of this request, a real person's name shows as "Company owner"."""
    session.info[SAMPLE_LOGIN_KEY] = True


def shown_name(session: Session) -> ColumnElement[str]:
    """User.name, unless a sample login is asking: then only sample people keep their names."""
    if not session.info.get(SAMPLE_LOGIN_KEY):
        return User.name  # type: ignore[return-value]
    return case(
        (func.lower(User.email).like(f"%@{SAMPLE_DOMAIN}"), User.name),
        else_=literal(HIDDEN_NAME),
    )


def shown_email(session: Session) -> ColumnElement[str]:
    if not session.info.get(SAMPLE_LOGIN_KEY):
        return User.email  # type: ignore[return-value]
    return case(
        (func.lower(User.email).like(f"%@{SAMPLE_DOMAIN}"), User.email),
        else_=literal(""),
    )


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
    is_sample: bool = False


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
                """select u.id, u.name, u.email, o.id as org_id, o.base_currency, o.timezone,
                          m.role, o.is_sample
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
    return person, Seat(
        row["org_id"], row["base_currency"], row["timezone"], row["role"], row["is_sample"]
    )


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

    def people(self, org_id: UUID) -> list[tuple[UUID, str]]:
        """Everyone in the organization, by name."""
        rows = self._session.execute(
            select(User.id, shown_name(self._session))
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == org_id)
            .order_by(User.name, User.id)
        )
        return [(row[0], row[1]) for row in rows]

    def current(self, org_id: UUID) -> Organization | None:
        return self._session.scalar(select(Organization).where(Organization.id == org_id))

    def belonging_to(
        self, user_id: UUID, *, sample_login: bool = False
    ) -> Sequence[tuple[Organization, str]]:
        """List memberships, hiding older copies of samples this person owns.

        A sample login sees only the newest sample company it was added to.
        """
        if sample_login:
            joined = self.newest_sample_joined(user_id)
            seat = self.membership(joined, user_id) if joined else None
            return [seat] if seat else []
        rows = self._session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at, Organization.id)
        )
        found = [(row[0], row[1]) for row in rows]
        newest: dict[str, Organization] = {}
        samples = (org for org, role in found if org.is_sample and role == "owner")
        for org in sorted(samples, key=lambda org: (org.created_at, -org.id.int), reverse=True):
            newest.setdefault(org.name, org)
        return [
            (org, role)
            for org, role in found
            if not org.is_sample or role != "owner" or newest.get(org.name) == org
        ]

    def newest_sample(self, user_id: UUID, name: str) -> UUID | None:
        """The latest version of this named sample company owned by the person."""
        return self._session.scalar(
            select(Organization.id)
            .join(Membership, Membership.org_id == Organization.id)
            .where(
                Membership.user_id == user_id,
                Membership.role == "owner",
                Organization.is_sample.is_(True),
                Organization.name == name,
            )
            .order_by(Organization.created_at.desc(), Organization.id)
            .limit(1)
        )

    def newest_sample_joined(self, user_id: UUID) -> UUID | None:
        """The newest sample company this person is in, in any role."""
        return self._session.scalar(
            select(Organization.id)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == user_id, Organization.is_sample.is_(True))
            .order_by(Organization.created_at.desc(), Organization.id)
            .limit(1)
        )

    def samples_made_since(self, user_id: UUID, since: datetime) -> int:
        return (
            self._session.scalar(
                select(func.count())
                .select_from(Organization)
                .join(Membership, Membership.org_id == Organization.id)
                .where(
                    Membership.user_id == user_id,
                    Organization.is_sample.is_(True),
                    Organization.created_at >= since,
                )
            )
            or 0
        )

    def create(
        self,
        *,
        name: str,
        base_currency: str,
        timezone: str,
        owner_id: UUID,
        is_sample: bool = False,
    ) -> Organization:
        """Add an organization and its first owner, then act inside it."""
        organization = Organization(
            id=uuid4(),
            name=name,
            base_currency=base_currency,
            timezone=timezone,
            is_sample=is_sample,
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
