"""Client invoices and the payments linked to them. Every query filters on the organization."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, func, select

from app.models import Charge, ClientStatement, Document, PaymentProof
from app.repositories.tenant import TenantRepository

# Proofs set aside or found to be copies never count.
HIDDEN = ("rejected", "duplicate")


@dataclass(frozen=True)
class Linked:
    """A payment proof linked to an invoice, and its bank row if the money arrived."""

    statement_id: UUID | None
    project_id: UUID
    document_id: UUID
    proof: PaymentProof
    charge: Charge | None


class InvoiceRepository(TenantRepository[ClientStatement]):
    model = ClientStatement

    def of_project(self, project_id: UUID) -> Sequence[ClientStatement]:
        """Numbered invoices, newest first."""
        return self._session.scalars(
            self._rows()
            .where(ClientStatement.project_id == project_id, ClientStatement.number.is_not(None))
            .order_by(ClientStatement.number.desc())
        ).all()

    def next_number(self) -> int:
        """Called while the company's turn is held, so two invoices never get one number."""
        top = self._session.scalar(
            select(func.max(ClientStatement.number)).where(ClientStatement.org_id == self._org_id)
        )
        return (top or 0) + 1

    def proofs(
        self, *, statement_ids: Collection[UUID] = (), project_id: UUID | None = None
    ) -> list[Linked]:
        """Proofs linked to these invoices, or every proof of a project, with their bank rows."""
        query = (
            select(PaymentProof, Charge)
            .join(
                Document,
                and_(
                    Document.org_id == PaymentProof.org_id,
                    Document.id == PaymentProof.document_id,
                ),
            )
            .outerjoin(
                Charge,
                and_(Charge.org_id == PaymentProof.org_id, Charge.id == PaymentProof.charge_id),
            )
            .where(PaymentProof.org_id == self._org_id, Document.status.not_in(HIDDEN))
            .order_by(PaymentProof.created_at, PaymentProof.id)
        )
        if project_id is not None:
            query = query.where(PaymentProof.project_id == project_id)
        else:
            if not statement_ids:
                return []
            query = query.where(PaymentProof.statement_id.in_(statement_ids))
        return [
            Linked(proof.statement_id, proof.project_id, proof.document_id, proof, charge)
            for proof, charge in self._session.execute(query)
        ]


def arrived_minor(charge: Charge | None) -> int:
    """What a bank's money-in row brought, in the company's currency. Zero without one."""
    if charge is None:
        return 0
    amount = (
        charge.base_amount_minor if charge.base_amount_minor is not None else charge.amount_minor
    )
    return -amount if amount < 0 else 0
