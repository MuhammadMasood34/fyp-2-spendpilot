"""Departments and approval requests. Every query filters on the organization."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from uuid import UUID

from sqlalchemy import Select, and_, exists, func, literal, or_, select, text

from app.models import (
    ApprovalRequest,
    ApprovalStep,
    ClientStatement,
    Department,
    Membership,
    Project,
    User,
)
from app.repositories.people import shown_name
from app.repositories.tenant import TenantRepository


@dataclass(frozen=True)
class Teammate:
    user_id: UUID
    name: str
    role: str
    department_id: UUID | None
    is_department_head: bool


class DepartmentRepository(TenantRepository[Department]):
    model = Department

    @cached_property
    def supports_heads(self) -> bool:
        return bool(
            self._session.scalar(
                text("""
                    select exists (
                        select 1 from information_schema.columns
                        where table_schema = 'public' and table_name = 'memberships'
                            and column_name = 'is_department_head'
                    )
                """)
            )
        )

    def listed(self) -> Sequence[Department]:
        return list(self._session.scalars(self._rows().order_by(Department.name, Department.id)))

    def named(self, name: str) -> Department | None:
        return self._session.scalar(
            self._rows().where(func.lower(Department.name) == name.strip().lower())
        )

    def people(self) -> list[Teammate]:
        """Everyone in the company with their department, by name."""
        is_head = Membership.is_department_head if self.supports_heads else literal(False)
        rows = self._session.execute(
            select(
                User.id,
                shown_name(self._session),
                Membership.role,
                Membership.department_id,
                is_head,
            )
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == self._org_id)
            .order_by(User.name, User.id)
        )
        return [Teammate(*row) for row in rows]

    def membership(self, user_id: UUID) -> Membership | None:
        return self._session.scalar(
            select(Membership).where(
                Membership.org_id == self._org_id, Membership.user_id == user_id
            )
        )

    def department_of(self, user_id: UUID) -> UUID | None:
        found = self.membership(user_id)
        return found.department_id if found else None

    def head(self, department_id: UUID) -> Membership | None:
        return self._session.scalar(
            select(Membership).where(
                Membership.org_id == self._org_id,
                Membership.department_id == department_id,
                Membership.is_department_head,
            )
        )


class ApprovalRepository(TenantRepository[ApprovalRequest]):
    model = ApprovalRequest

    def _seen_by(self, user_id: UUID, department_id: UUID | None) -> object:
        """The sender, anyone it was sent or forwarded to, and the department it was sent to."""
        reached = [ApprovalStep.to_user_id == user_id, ApprovalStep.actor_id == user_id]
        if department_id is not None:
            reached.append(ApprovalStep.to_department_id == department_id)
        return or_(
            ApprovalRequest.sent_by == user_id,
            exists().where(
                ApprovalStep.org_id == ApprovalRequest.org_id,
                ApprovalStep.request_id == ApprovalRequest.id,
                or_(*reached),
            ),
        )

    def visible(
        self, request_id: UUID, user_id: UUID, department_id: UUID | None, *, everyone: bool
    ) -> ApprovalRequest | None:
        query = self._rows().where(ApprovalRequest.id == request_id)
        if not everyone:
            query = query.where(self._seen_by(user_id, department_id))  # type: ignore[arg-type]
        return self._session.scalar(query)

    def waiting_for(self, user_id: UUID, department_id: UUID | None) -> list[ApprovalRequest]:
        holders = [ApprovalRequest.to_user_id == user_id]
        if department_id is not None:
            holders.append(ApprovalRequest.to_department_id == department_id)
        return list(
            self._session.scalars(
                self._rows()
                .where(ApprovalRequest.state == "waiting", or_(*holders))
                .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id)
            )
        )

    def sent_by(self, user_id: UUID, limit: int = 100) -> list[ApprovalRequest]:
        return list(
            self._session.scalars(
                self._rows()
                .where(ApprovalRequest.sent_by == user_id)
                .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id)
                .limit(limit)
            )
        )

    def steps(self, request_ids: Sequence[UUID]) -> dict[UUID, list[ApprovalStep]]:
        found: dict[UUID, list[ApprovalStep]] = {request_id: [] for request_id in request_ids}
        if not request_ids:
            return found
        rows = self._session.scalars(
            select(ApprovalStep)
            .where(
                and_(
                    ApprovalStep.org_id == self._org_id,
                    ApprovalStep.request_id.in_(request_ids),
                )
            )
            .order_by(ApprovalStep.created_at, ApprovalStep.id)
        )
        for step in rows:
            found[step.request_id].append(step)
        return found

    def add_step(self, step: ApprovalStep) -> ApprovalStep:
        step.org_id = self._org_id
        self._session.add(step)
        self._session.flush()
        return step

    def _invoices(self) -> Select[ClientStatement, str]:
        return (
            select(ClientStatement, Project.name)
            .join(
                Project,
                and_(
                    Project.org_id == ClientStatement.org_id,
                    Project.id == ClientStatement.project_id,
                ),
            )
            .where(
                ClientStatement.org_id == self._org_id,
                ClientStatement.number.is_not(None),
            )
        )

    def invoices(self, limit: int = 50) -> list[tuple[ClientStatement, str]]:
        """Issued invoices, newest first, with their project's name."""
        rows = self._session.execute(
            self._invoices().order_by(ClientStatement.number.desc()).limit(limit)
        )
        return [(row[0], row[1]) for row in rows]

    def invoice(self, statement_id: UUID) -> tuple[ClientStatement, str] | None:
        row = self._session.execute(
            self._invoices().where(ClientStatement.id == statement_id)
        ).first()
        return (row[0], row[1]) if row else None
