"""Clients, projects and invitations."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Client, Invitation, Project
from app.repositories.tenant import TenantRepository


class ClientRepository(TenantRepository[Client]):
    model = Client

    def names(self, ids: set[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        rows = self._session.execute(
            select(Client.id, Client.name).where(Client.org_id == self._org_id, Client.id.in_(ids))
        )
        return {row[0]: row[1] for row in rows}


class ProjectRepository(TenantRepository[Project]):
    model = Project

    def colors_in_use(self) -> Sequence[int]:
        slots = self._session.scalars(
            select(Project.color_slot).where(
                Project.org_id == self._org_id, Project.color_slot.is_not(None)
            )
        )
        return [slot for slot in slots if slot is not None]

    def in_order(self) -> list[Project]:
        """Every project, archived too, in the order they were made."""
        return list(self._session.scalars(self._rows().order_by(Project.created_at, Project.id)))


class InvitationRepository(TenantRepository[Invitation]):
    model = Invitation

    @staticmethod
    def by_hash(session: Session, token_hash: str) -> Invitation | None:
        """The one lookup without an org_id: the caller holds a link and is not a member yet."""
        return session.scalar(select(Invitation).where(Invitation.token_hash == token_hash))

    def pending_for(self, email: str, now: datetime) -> Invitation | None:
        return self._session.scalar(
            self._rows().where(
                Invitation.email == email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now,
            )
        )
