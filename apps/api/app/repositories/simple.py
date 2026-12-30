"""What the simple screens read: booked costs, receipts, bank payments and history.

Every query filters on the organization. Row-level security checks it again.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Charge,
    Document,
    Match,
    Membership,
    Project,
    Receipt,
    ReceiptLine,
    SplitLine,
    SplitSet,
    User,
    Vendor,
)
from app.repositories.bank import CONFIRMED, PROPOSED
from app.repositories.people import shown_email, shown_name

APPROVED = "approved"
HIDDEN = ("duplicate", "rejected")


@dataclass(frozen=True)
class BookedLine:
    """One project's part of a booked charge, with the receipt behind it if there is one."""

    project_id: UUID
    amount_minor: int
    charge: Charge
    vendor_name: str | None
    document_id: UUID | None
    document_status: str | None
    line_id: UUID | None = None
    """The split line, which an invoice holds."""


@dataclass(frozen=True)
class DocumentFacts:
    document: Document
    receipt: Receipt | None
    vendor_name: str | None


@dataclass(frozen=True)
class Booking:
    """The confirmed charge behind a receipt, and its current split."""

    receipt_id: UUID
    charge: Charge
    parts: list[tuple[UUID, str, int, int]]  # project, name, share_bp, amount


@dataclass(frozen=True)
class ChargeLink:
    """A receipt confirmed or proposed for a bank charge."""

    charge_id: UUID
    state: str
    receipt_id: UUID
    document_id: UUID
    document_status: str
    vendor_name: str | None


class SimpleRepository:
    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def booked_lines(self, first: date, after: date) -> list[BookedLine]:
        """Current split lines of charges in these days, with any confirmed receipt."""
        rows = self._session.execute(
            select(
                SplitLine.project_id,
                SplitLine.amount_minor,
                Charge,
                Vendor.name,
                Receipt.document_id,
                Document.status,
                SplitLine.id,
            )
            .join(
                SplitSet,
                and_(SplitSet.org_id == SplitLine.org_id, SplitSet.id == SplitLine.split_set_id),
            )
            .join(Charge, and_(Charge.org_id == SplitSet.org_id, Charge.id == SplitSet.charge_id))
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
            .outerjoin(
                Match,
                and_(
                    Match.org_id == Charge.org_id,
                    Match.charge_id == Charge.id,
                    Match.state == CONFIRMED,
                ),
            )
            .outerjoin(
                Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id)
            )
            .outerjoin(
                Document,
                and_(Document.org_id == Receipt.org_id, Document.id == Receipt.document_id),
            )
            .where(
                SplitLine.org_id == self._org_id,
                SplitSet.is_current,
                Charge.posted_on >= first,
                Charge.posted_on < after,
            )
            .order_by(Charge.posted_on.desc(), Charge.id)
        )
        return [
            BookedLine(row[0], int(row[1]), row[2], row[3], row[4], row[5], row[6]) for row in rows
        ]

    def documents(self, limit: int = 300) -> list[DocumentFacts]:
        rows = self._session.execute(
            select(Document, Receipt, Vendor.name)
            .outerjoin(
                Receipt, and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id)
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(
                Document.org_id == self._org_id,
                Document.status.not_in(HIDDEN),
                Document.kind == "receipt",
            )
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
        )
        return [DocumentFacts(row[0], row[1], row[2]) for row in rows]

    def first_lines(self, receipt_ids: Collection[UUID]) -> dict[UUID, str]:
        """Each receipt's first line of text, for guessing what kind of cost it is."""
        if not receipt_ids:
            return {}
        rows = self._session.execute(
            select(ReceiptLine.receipt_id, ReceiptLine.text)
            .where(ReceiptLine.org_id == self._org_id, ReceiptLine.receipt_id.in_(receipt_ids))
            .order_by(ReceiptLine.receipt_id, ReceiptLine.id)
        )
        found: dict[UUID, str] = {}
        for receipt_id, text in rows:
            found.setdefault(receipt_id, text)
        return found

    def bookings(self, receipt_ids: Collection[UUID]) -> dict[UUID, Booking]:
        if not receipt_ids:
            return {}
        matched = self._session.execute(
            select(Match.receipt_id, Charge)
            .join(Charge, and_(Charge.org_id == Match.org_id, Charge.id == Match.charge_id))
            .where(
                Match.org_id == self._org_id,
                Match.state == CONFIRMED,
                Match.receipt_id.in_(receipt_ids),
            )
        ).all()
        charges = {charge.id: (receipt_id, charge) for receipt_id, charge in matched}
        parts = self.split_parts(list(charges))
        return {
            receipt_id: Booking(receipt_id, charge, parts.get(charge.id, []))
            for receipt_id, charge in charges.values()
        }

    def split_parts(
        self, charge_ids: Collection[UUID]
    ) -> dict[UUID, list[tuple[UUID, str, int, int]]]:
        if not charge_ids:
            return {}
        rows = self._session.execute(
            select(
                SplitSet.charge_id,
                SplitLine.project_id,
                Project.name,
                SplitLine.share_bp,
                SplitLine.amount_minor,
            )
            .join(
                SplitLine,
                and_(SplitLine.org_id == SplitSet.org_id, SplitLine.split_set_id == SplitSet.id),
            )
            .join(
                Project,
                and_(Project.org_id == SplitLine.org_id, Project.id == SplitLine.project_id),
            )
            .where(
                SplitSet.org_id == self._org_id,
                SplitSet.is_current,
                SplitSet.charge_id.in_(charge_ids),
            )
            .order_by(SplitLine.share_bp.desc(), Project.name)
        )
        found: dict[UUID, list[tuple[UUID, str, int, int]]] = {}
        for charge_id, project_id, name, share, amount in rows:
            found.setdefault(charge_id, []).append((project_id, name, int(share), int(amount)))
        return found

    def bank_charges(self) -> Sequence[Charge]:
        """Charges from statements, newest first."""
        return self._session.scalars(
            select(Charge)
            .where(Charge.org_id == self._org_id, Charge.import_id.is_not(None))
            .order_by(Charge.posted_on.desc(), Charge.id)
        ).all()

    def links(self, charge_ids: Collection[UUID]) -> list[ChargeLink]:
        if not charge_ids:
            return []
        rows = self._session.execute(
            select(
                Match.charge_id,
                Match.state,
                Match.receipt_id,
                Receipt.document_id,
                Document.status,
                Vendor.name,
            )
            .join(Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id))
            .join(
                Document,
                and_(Document.org_id == Receipt.org_id, Document.id == Receipt.document_id),
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(
                Match.org_id == self._org_id,
                Match.charge_id.in_(charge_ids),
                Match.state.in_((CONFIRMED, PROPOSED)),
            )
            .order_by(Match.created_at)
        )
        return [ChargeLink(*row) for row in rows]

    def split_charges(self, charge_ids: Collection[UUID]) -> set[UUID]:
        """Which of these charges have a current split."""
        if not charge_ids:
            return set()
        return set(
            self._session.scalars(
                select(SplitSet.charge_id).where(
                    SplitSet.org_id == self._org_id,
                    SplitSet.is_current,
                    SplitSet.charge_id.in_(charge_ids),
                )
            )
        )

    def waiting_receipts(self) -> dict[UUID, Charge]:
        """Receipts booked while their bank payment isn't on a statement yet."""
        rows = self._session.execute(
            select(Match.receipt_id, Charge)
            .join(Charge, and_(Charge.org_id == Match.org_id, Charge.id == Match.charge_id))
            .where(
                Match.org_id == self._org_id,
                Match.state == CONFIRMED,
                Charge.import_id.is_(None),
                Charge.fingerprint.like("waiting:%"),
            )
        ).all()
        return {receipt_id: charge for receipt_id, charge in rows}

    def history(self, actions: Collection[str], limit: int = 100) -> Sequence[AuditEvent]:
        """Apply the Team History filters before limiting the recent events."""
        return self._session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.org_id == self._org_id,
                AuditEvent.actor_id.is_not(None),
                AuditEvent.action.in_(actions),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
            .limit(limit)
        ).all()

    def members(self) -> list[tuple[UUID, str, str, str]]:
        """Everyone in the organization: id, name, email and role."""
        rows = self._session.execute(
            select(User.id, shown_name(self._session), shown_email(self._session), Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == self._org_id)
            .order_by(Membership.created_at, User.name)
        )
        return [(row[0], row[1], row[2], row[3]) for row in rows]

    def vendors_of_documents(self, ids: Collection[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        rows = self._session.execute(
            select(Receipt.document_id, Vendor.name)
            .join(
                Vendor,
                and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id),
            )
            .where(Receipt.org_id == self._org_id, Receipt.document_id.in_(ids))
        )
        return {row[0]: row[1] for row in rows}
