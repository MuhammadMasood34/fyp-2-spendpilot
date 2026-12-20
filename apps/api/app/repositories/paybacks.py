"""Pay back the team. Every query filters on the organization."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, select

from app.models import Document, Payback, Receipt, Vendor
from app.repositories.tenant import TenantRepository


class PaybackRepository(TenantRepository[Payback]):
    model = Payback

    def of_document(self, document_id: UUID) -> Payback | None:
        return self._session.scalar(self._rows().where(Payback.document_id == document_id))

    def one(self, payback_id: UUID, only: UUID | None = None) -> Payback | None:
        query = self._rows().where(Payback.id == payback_id).with_for_update()
        if only is not None:
            query = query.where(Payback.requested_by == only)
        return self._session.scalar(query)

    def listed(
        self, only: UUID | None = None
    ) -> Sequence[tuple[Payback, Document, Receipt | None, str | None]]:
        """Requests, newest first, with their receipt. only: one person's own."""
        query = (
            select(Payback, Document, Receipt, Vendor.name)
            .join(
                Document,
                and_(Document.org_id == Payback.org_id, Document.id == Payback.document_id),
            )
            .outerjoin(
                Receipt,
                and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id),
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(Payback.org_id == self._org_id)
            .order_by(Payback.created_at.desc(), Payback.id)
        )
        if only is not None:
            query = query.where(Payback.requested_by == only)
        return [(row[0], row[1], row[2], row[3]) for row in self._session.execute(query)]

    def transfers(self) -> dict[UUID, UUID]:
        """Bank transfers that paid someone back, by charge, with the person paid."""
        rows = self._session.execute(
            select(Payback.charge_id, Payback.requested_by).where(
                Payback.org_id == self._org_id, Payback.charge_id.is_not(None)
            )
        )
        return {charge_id: person for charge_id, person in rows if charge_id is not None}
