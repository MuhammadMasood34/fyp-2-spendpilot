"""Users and the organizations they belong to. These run before app.org_id is set."""

from collections.abc import Sequence
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import act_as
from app.models import Membership, Organization, User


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
