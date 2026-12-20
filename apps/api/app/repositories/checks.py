"""The receipt check's stored facts. Every query filters on the organization."""

from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert

from app.models import Document, FileCheck, Receipt
from app.repositories.tenant import TenantRepository


class FileCheckRepository(TenantRepository[FileCheck]):
    model = FileCheck

    def save_facts(self, document_id: UUID, facts: dict[str, Any]) -> None:
        """Written when a file is read. A second reading keeps who checked it."""
        self._session.execute(
            insert(FileCheck)
            .values(org_id=self._org_id, document_id=document_id, facts=facts)
            .on_conflict_do_update(
                constraint="uq_file_checks_document_id",
                set_={"facts": facts, "version": FileCheck.version + 1},
                where=FileCheck.org_id == self._org_id,
            )
        )

    def has_look(self, document_id: UUID) -> bool:
        found = self.of(document_id)
        return found is not None and found.look is not None

    def save_look(self, document_id: UUID, look: dict[str, Any]) -> None:
        found = self.of(document_id, for_update=True)
        if found is not None:
            found.look = look
            found.version += 1

    def of(self, document_id: UUID, *, for_update: bool = False) -> FileCheck | None:
        query = self._rows().where(FileCheck.document_id == document_id)
        return self._session.scalar(query.with_for_update() if for_update else query)

    def of_many(self, document_ids: Collection[UUID]) -> dict[UUID, FileCheck]:
        if not document_ids:
            return {}
        rows = self._session.scalars(
            select(FileCheck).where(
                FileCheck.org_id == self._org_id, FileCheck.document_id.in_(document_ids)
            )
        )
        return {row.document_id: row for row in rows}

    def mark_checked(self, document_id: UUID, person: UUID, when: datetime) -> FileCheck:
        found = self.of(document_id, for_update=True)
        if found is None:
            found = self.add(FileCheck(document_id=document_id, facts={}))
        found.checked_by = person
        found.checked_at = when
        found.version += 1
        self._session.flush()
        return found

    def same_number(self, receipt: Receipt) -> bool:
        """Another receipt from the same seller with the same receipt number, still in use."""
        if not receipt.invoice_number or receipt.vendor_id is None:
            return False
        found = self._session.scalar(
            select(Receipt.id)
            .join(
                Document,
                and_(Document.org_id == Receipt.org_id, Document.id == Receipt.document_id),
            )
            .where(
                Receipt.org_id == self._org_id,
                Receipt.id != receipt.id,
                Receipt.vendor_id == receipt.vendor_id,
                func.lower(Receipt.invoice_number) == receipt.invoice_number.lower(),
                Document.status.not_in(("rejected", "duplicate")),
            )
            .limit(1)
        )
        return found is not None
