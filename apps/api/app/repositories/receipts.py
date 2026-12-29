"""Documents, what was read from them, and vendors.

A member sees only the documents they added. `only` is that member's id, or None for an owner, who
sees everything. Methods that look wider than that say so.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    ScalarSelect,
    Select,
    TextClause,
    and_,
    delete,
    func,
    literal,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from app.domain.checks import ReadLine
from app.domain.duplicates import SAME_IMAGE, DuplicateReason, Fingerprint
from app.domain.money import Currency
from app.domain.vendors import KnownVendor
from app.models import (
    Document,
    DocumentEvent,
    Extraction,
    Match,
    Project,
    Receipt,
    ReceiptLine,
    User,
    Vendor,
)
from app.repositories.people import shown_name
from app.repositories.tenant import TenantRepository, decode_cursor, encode_cursor

BEING_READ = ("uploaded", "reading", "checking", "matching")
OPEN = ("ready", "needs_check")
FINISHED = ("approved", "duplicate", "rejected")
ENDED = ("duplicate", "rejected", "failed")


@dataclass(frozen=True)
class InboxRow:
    document: Document
    vendor_name: str | None
    currency: str | None
    total_minor: int | None
    checks: dict[str, Any] | None
    match_state: str | None = None


def _match_state() -> ScalarSelect[str | None]:
    """Confirmed if any match is, otherwise proposed if any is. "confirmed" sorts first."""
    return (
        select(func.min(Match.state))
        .where(
            Match.org_id == Receipt.org_id,
            Match.receipt_id == Receipt.id,
            Match.state.in_(("confirmed", "proposed")),
        )
        .correlate(Receipt)
        .scalar_subquery()
    )


@dataclass(frozen=True)
class OpenDocument:
    document: Document
    added_by: str | None
    project_name: str | None
    receipt: Receipt | None
    vendor_name: str | None
    reading: Extraction | None


class DocumentRepository(TenantRepository[Document]):
    model = Document

    def __init__(self, session: Session, org_id: UUID, only: UUID | None = None) -> None:
        super().__init__(session, org_id)
        self._only = only

    def _rows(self) -> Select[Document]:
        rows = super()._rows()
        return rows if self._only is None else rows.where(Document.uploaded_by == self._only)

    def by_sha256(self, sha256: str) -> Document | None:
        """Looks at everyone's files, so the caller must not show a member what it finds."""
        return self._session.scalar(super()._rows().where(Document.sha256 == sha256))

    def added_in_last_hour(self, user_id: UUID) -> int:
        return (
            self._session.scalar(
                select(func.count())
                .select_from(Document)
                .where(
                    Document.org_id == self._org_id,
                    Document.uploaded_by == user_id,
                    Document.created_at > func.now() - timedelta(hours=1),
                )
            )
            or 0
        )

    def inbox(
        self, *, done: bool, limit: int, cursor: str | None
    ) -> tuple[list[InboxRow], str | None]:
        """Newest first, with the vendor and total when they have been read."""
        finished = Document.status.in_(FINISHED)
        query = (
            self._inbox_rows()
            .where(finished if done else ~finished)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit + 1)
        )
        if cursor is not None:
            query = query.where(tuple_(Document.created_at, Document.id) < decode_cursor(cursor))
        rows = [InboxRow(*row) for row in self._session.execute(query)]
        more = len(rows) > limit
        rows = rows[:limit]
        return rows, encode_cursor(rows[-1].document) if more else None

    def row(self, document_id: UUID) -> InboxRow | None:
        found = self._session.execute(
            self._inbox_rows().where(Document.id == document_id)
        ).one_or_none()
        return InboxRow(*found) if found else None

    def opened(self, document_id: UUID) -> OpenDocument | None:
        """Everything the review panel needs that has one row each, in one trip."""
        newest = (
            select(Extraction)
            .where(Extraction.org_id == Document.org_id, Extraction.document_id == Document.id)
            .order_by(Extraction.version.desc())
            .limit(1)
            .lateral("newest")
        )
        reading = aliased(Extraction, newest)
        found = self._session.execute(
            self._rows()
            .outerjoin(User, User.id == Document.uploaded_by)
            .outerjoin(
                Project, and_(Project.org_id == Document.org_id, Project.id == Document.project_id)
            )
            .outerjoin(
                Receipt,
                and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id),
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Document.org_id, Vendor.id == Receipt.vendor_id)
            )
            .outerjoin(reading, literal(True))
            .add_columns(shown_name(self._session), Project.name, Receipt, Vendor.name, reading)
            .where(Document.id == document_id)
        ).one_or_none()
        return OpenDocument(*found) if found else None

    def progress(self, document_id: UUID) -> tuple[Document, list[DocumentEvent]] | None:
        """A document and what happened in its latest attempt, in one trip to the database."""
        newest = (
            select(func.max(DocumentEvent.attempt))
            .where(DocumentEvent.org_id == self._org_id, DocumentEvent.document_id == document_id)
            .scalar_subquery()
        )
        rows = self._session.execute(
            self._rows()
            .outerjoin(
                DocumentEvent,
                and_(
                    DocumentEvent.org_id == Document.org_id,
                    DocumentEvent.document_id == Document.id,
                    DocumentEvent.attempt == newest,
                ),
            )
            .add_columns(DocumentEvent)
            .where(Document.id == document_id)
            .order_by(DocumentEvent.created_at, DocumentEvent.id)
        ).all()
        if not rows:
            return None
        return rows[0][0], [row[1] for row in rows if row[1] is not None]

    def _inbox_rows(
        self,
    ) -> Select[Document, str | None, str | None, int | None, Any, str | None]:
        newest = (
            select(Extraction.confidence["fields"].label("fields"))
            .where(Extraction.org_id == Document.org_id, Extraction.document_id == Document.id)
            .order_by(Extraction.version.desc())
            .limit(1)
            .lateral("newest")
        )
        return (
            self._rows()
            .outerjoin(
                Receipt,
                and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id),
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Document.org_id, Vendor.id == Receipt.vendor_id)
            )
            .outerjoin(newest, literal(True))
            .add_columns(
                Vendor.name, Receipt.currency, Receipt.total_minor, newest.c.fields, _match_state()
            )
        )

    def waiting(self) -> int:
        """How many are waiting for a person."""
        rows = self._rows().where(Document.status.in_((*OPEN, "failed"))).subquery()
        return self._session.scalar(select(func.count()).select_from(rows)) or 0

    def might_be_duplicates(self, new: Fingerprint) -> list[Fingerprint]:
        """Everyone's documents with the same details or a picture that looks the same."""
        same: list[ColumnElement[bool] | TextClause] = []
        if new.image_hash:
            same.append(
                text(
                    "bit_count(('x' || documents.image_hash)::bit(256)"
                    " # ('x' || cast(:image_hash as text))::bit(256)) <= :same_image"
                ).bindparams(image_hash=new.image_hash, same_image=SAME_IMAGE)
            )
        if new.vendor_id and new.issued_on and new.total_minor is not None:
            same.append(
                and_(
                    Receipt.vendor_id == new.vendor_id,
                    Receipt.issued_on == new.issued_on,
                    Receipt.total_minor == new.total_minor,
                )
            )
        if not same:
            return []
        rows = self._session.execute(
            select(
                Document.id,
                Document.image_hash,
                Receipt.vendor_id,
                Receipt.issued_on,
                Receipt.currency,
                Receipt.total_minor,
            )
            .join(
                Receipt,
                and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id),
            )
            .where(
                Document.org_id == self._org_id,
                Document.id != new.document_id,
                # One already marked as a copy of this, or kept beside it, is settled.
                Document.duplicate_of.is_distinct_from(new.document_id),
                Document.status.not_in(ENDED),
                or_(*same),
            )
            .order_by(Document.created_at, Document.id)
            .limit(50)
        )
        return [Fingerprint(*row) for row in rows]

    def copies_of(self, document_id: UUID) -> Sequence[Document]:
        """Those still waiting for someone to decide."""
        return self._session.scalars(
            self._rows()
            .where(
                Document.duplicate_of == document_id,
                Document.duplicate_reason != DuplicateReason.KEPT,
                Document.status.in_(OPEN),
            )
            .order_by(Document.created_at, Document.id)
            .with_for_update()
        ).all()

    def others_read(self, document_id: UUID) -> int:
        """How many other receipts a new one is compared with."""
        return (
            self._session.scalar(
                select(func.count())
                .select_from(Document)
                .where(
                    Document.org_id == self._org_id,
                    Document.id != document_id,
                    Document.status.not_in((*ENDED, *BEING_READ)),
                )
            )
            or 0
        )


class EventRepository(TenantRepository[DocumentEvent]):
    model = DocumentEvent

    def say(
        self, document_id: UUID, *, step: str, attempt: int, message: str, duration_ms: int = 0
    ) -> None:
        """Once per step and attempt. A job that runs twice does not say things twice."""
        self._session.execute(
            insert(DocumentEvent)
            .values(
                org_id=self._org_id,
                created_at=func.clock_timestamp(),
                document_id=document_id,
                step=step,
                attempt=attempt,
                message=message,
                duration_ms=duration_ms,
            )
            .on_conflict_do_nothing(constraint="uq_document_events_document_id_step_attempt")
        )

    def latest_attempt(self, document_id: UUID) -> int:
        return (
            self._session.scalar(
                select(func.max(DocumentEvent.attempt)).where(
                    DocumentEvent.org_id == self._org_id, DocumentEvent.document_id == document_id
                )
            )
            or 1
        )


class ExtractionRepository(TenantRepository[Extraction]):
    model = Extraction

    def version(self, document_id: UUID, version: int) -> Extraction | None:
        return self._session.scalar(
            self._rows().where(Extraction.document_id == document_id, Extraction.version == version)
        )

    def newest_by_model(self, document_id: UUID) -> Extraction | None:
        """The model's latest reading, kept as it was, whatever a person changed after it."""
        return self._session.scalar(
            self._rows()
            .where(Extraction.document_id == document_id, Extraction.provider != "person")
            .order_by(Extraction.version.desc())
            .limit(1)
        )

    def changed_by_person(self, document_id: UUID) -> bool:
        return (
            self._session.scalar(
                self._rows()
                .where(Extraction.document_id == document_id, Extraction.provider == "person")
                .limit(1)
            )
            is not None
        )

    def newest(self, document_id: UUID) -> Extraction | None:
        """Its confidence describes the receipt as it stands."""
        return self._session.scalar(
            self._rows()
            .where(Extraction.document_id == document_id)
            .order_by(Extraction.version.desc())
            .limit(1)
        )

    def spent_this_month_micros(self) -> int:
        return int(
            self._session.scalar(
                select(func.coalesce(func.sum(Extraction.cost_micros), 0)).where(
                    Extraction.org_id == self._org_id,
                    Extraction.created_at >= func.date_trunc("month", func.now()),
                )
            )
            or 0
        )


class ReceiptRepository(TenantRepository[Receipt]):
    model = Receipt

    def __init__(self, session: Session, org_id: UUID, only: UUID | None = None) -> None:
        super().__init__(session, org_id)
        self._only = only

    def _rows(self) -> Select[Receipt]:
        rows = super()._rows()
        if self._only is None:
            return rows
        mine = select(Document.id).where(
            Document.org_id == self._org_id, Document.uploaded_by == self._only
        )
        return rows.where(Receipt.document_id.in_(mine))

    def of_document(self, document_id: UUID) -> Receipt | None:
        return self._session.scalar(self._rows().where(Receipt.document_id == document_id))

    def of_vendor_for_update(self, vendor_id: UUID, *, besides: UUID) -> Sequence[Receipt]:
        return self._session.scalars(
            self._rows()
            .where(Receipt.vendor_id == vendor_id, Receipt.id != besides)
            .order_by(Receipt.created_at, Receipt.id)
            .with_for_update()
        ).all()

    def count_of_vendor(self, vendor_id: UUID, *, besides: UUID) -> int:
        others = (
            self._rows().where(Receipt.vendor_id == vendor_id, Receipt.id != besides).subquery()
        )
        return self._session.scalar(select(func.count()).select_from(others)) or 0

    def lines(self, receipt_id: UUID) -> Sequence[ReceiptLine]:
        return self._session.scalars(
            select(ReceiptLine)
            .where(ReceiptLine.org_id == self._org_id, ReceiptLine.receipt_id == receipt_id)
            .order_by(ReceiptLine.created_at)
        ).all()

    def replace_lines(self, receipt_id: UUID, lines: Iterable[ReadLine]) -> None:
        self._session.execute(
            delete(ReceiptLine).where(
                ReceiptLine.org_id == self._org_id, ReceiptLine.receipt_id == receipt_id
            )
        )
        rows = [
            {
                "org_id": self._org_id,
                "receipt_id": receipt_id,
                "text": line.text,
                "amount_minor": line.amount_minor,
                # One microsecond apart, so they come back in the order they are printed.
                "created_at": func.now() + timedelta(microseconds=place),
            }
            for place, line in enumerate(lines)
        ]
        if rows:
            self._session.execute(insert(ReceiptLine).values(rows))


class VendorRepository(TenantRepository[Vendor]):
    model = Vendor

    def known(self, only: UUID | None = None) -> list[KnownVendor]:
        """Every vendor, or only those on one member's own receipts."""
        return [
            KnownVendor(row.id, row.name, tuple(row.aliases))
            for row in self._session.scalars(self._visible(only).order_by(Vendor.created_at))
        ]

    def all_for_update(self) -> Sequence[Vendor]:
        return self._session.scalars(self._rows().order_by(Vendor.id).with_for_update()).all()

    def in_use(
        self, *, only: UUID | None, limit: int, cursor: str | None
    ) -> tuple[list[Vendor], str | None]:
        """Vendors that at least one receipt points to."""
        used = Vendor.id.in_(self._on_receipts(only))
        return self.page(limit=limit, cursor=cursor, where=[used])

    def currencies_used(self) -> dict[UUID, set[Currency]]:
        rows = self._session.execute(
            select(Receipt.vendor_id, Receipt.currency)
            .where(Receipt.org_id == self._org_id, Receipt.vendor_id.is_not(None))
            .distinct()
        )
        used: dict[UUID, set[Currency]] = {}
        for vendor_id, currency in rows:
            if vendor_id is not None:
                used.setdefault(vendor_id, set()).add(Currency(currency))
        return used

    def _visible(self, only: UUID | None) -> Select[Vendor]:
        rows = self._rows()
        return rows if only is None else rows.where(Vendor.id.in_(self._on_receipts(only)))

    def _on_receipts(self, only: UUID | None) -> Select[UUID | None]:
        query = select(Receipt.vendor_id).where(
            Receipt.org_id == self._org_id, Receipt.vendor_id.is_not(None)
        )
        if only is None:
            return query
        return query.join(
            Document, and_(Document.org_id == Receipt.org_id, Document.id == Receipt.document_id)
        ).where(Document.uploaded_by == only)


class ProjectNameRepository:
    """Ids and names of active projects. Budgets and fees are not even read."""

    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def active(self) -> list[tuple[UUID, str]]:
        rows = self._session.execute(
            select(Project.id, Project.name)
            .where(Project.org_id == self._org_id, Project.archived_at.is_(None))
            .order_by(Project.created_at, Project.id)
        )
        return [(row[0], row[1]) for row in rows]

    def name(self, project_id: UUID, *, active_only: bool = False) -> str | None:
        query = select(Project.name).where(Project.org_id == self._org_id, Project.id == project_id)
        if active_only:
            query = query.where(Project.archived_at.is_(None))
        return self._session.scalar(query)
