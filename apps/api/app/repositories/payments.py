"""Client payment proofs and the bank's money-in rows. Every query filters on the organization."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import and_, func, select

from app.models import Account, Charge, Document, Match, PaymentProof, Project, SplitSet
from app.repositories.tenant import TenantRepository

HIDDEN = ("duplicate", "rejected")


@dataclass(frozen=True)
class ProofFacts:
    proof: PaymentProof
    document: Document
    project_name: str


class PaymentRepository(TenantRepository[PaymentProof]):
    model = PaymentProof

    def of_document(self, document_id: UUID) -> PaymentProof | None:
        return self._session.scalar(self._rows().where(PaymentProof.document_id == document_id))

    def of_document_for_update(self, document_id: UUID) -> PaymentProof | None:
        return self._session.scalar(
            self._rows().where(PaymentProof.document_id == document_id).with_for_update()
        )

    def listed(self) -> list[ProofFacts]:
        """Proofs still in use, oldest first: of two that share a reference, the first keeps it."""
        rows = self._session.execute(
            select(PaymentProof, Document, Project.name)
            .join(
                Document,
                and_(
                    Document.org_id == PaymentProof.org_id,
                    Document.id == PaymentProof.document_id,
                ),
            )
            .join(
                Project,
                and_(Project.org_id == PaymentProof.org_id, Project.id == PaymentProof.project_id),
            )
            .where(PaymentProof.org_id == self._org_id, Document.status.not_in(HIDDEN))
            .order_by(PaymentProof.created_at, PaymentProof.id)
        )
        return [ProofFacts(row[0], row[1], row[2]) for row in rows]

    def money_in(self) -> Sequence[Charge]:
        """Money-in rows from bank statements that no receipt explains: refunds from sellers are
        matched to a credit note or split as a cost, so they are left out."""
        explained = select(Match.charge_id).where(
            Match.org_id == self._org_id, Match.state.in_(("confirmed", "proposed"))
        )
        split = select(SplitSet.charge_id).where(
            SplitSet.org_id == self._org_id, SplitSet.is_current
        )
        return self._session.scalars(
            select(Charge)
            .where(
                Charge.org_id == self._org_id,
                Charge.import_id.is_not(None),
                Charge.amount_minor < 0,
                Charge.vendor_id.is_(None),
                Charge.id.not_in(explained),
                Charge.id.not_in(split),
            )
            .order_by(Charge.posted_on, Charge.id)
        ).all()

    def charge(self, charge_id: UUID) -> Charge | None:
        return self._session.scalar(
            select(Charge).where(Charge.org_id == self._org_id, Charge.id == charge_id)
        )

    def covered(self) -> list[tuple[str, date, date]]:
        """The days each bank account's statements cover, with its currency."""
        rows = self._session.execute(
            select(Account.currency, func.min(Charge.posted_on), func.max(Charge.posted_on))
            .join(
                Account,
                and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id),
            )
            .where(Charge.org_id == self._org_id, Charge.import_id.is_not(None))
            .group_by(Account.id, Account.currency)
        )
        return [(str(row[0]), row[1], row[2]) for row in rows]
