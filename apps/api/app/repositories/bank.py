"""Accounts, statements, charges, exchange rates and matches."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.money import Currency
from app.domain.rates import Rate
from app.models import (
    Account,
    Charge,
    Document,
    FxRate,
    Match,
    Receipt,
    SplitSet,
    StatementImport,
    Vendor,
)
from app.repositories.receipts import OPEN
from app.repositories.tenant import TenantRepository, decode_place, encode_place

PROPOSED, CONFIRMED, REJECTED = "proposed", "confirmed", "rejected"
CASH = "cash"


class AccountRepository(TenantRepository[Account]):
    model = Account

    def in_order(self) -> Sequence[Account]:
        return self._session.scalars(self._rows().order_by(Account.created_at, Account.id)).all()


class ImportRepository(TenantRepository[StatementImport]):
    model = StatementImport

    def latest(self, account_id: UUID) -> StatementImport | None:
        """Its column mapping is what the account's next file starts from."""
        return self._session.scalar(
            self._rows()
            .where(StatementImport.account_id == account_id)
            .order_by(StatementImport.created_at.desc())
            .limit(1)
        )


class RateRepository(TenantRepository[FxRate]):
    model = FxRate

    def all(self) -> list[Rate]:
        rows = self._session.scalars(self._rows())
        return [as_rate(row) for row in rows]


def as_rate(row: FxRate) -> Rate:
    return Rate(
        row.on, Currency(row.base), Currency(row.quote), row.rate, row.source, row.created_at
    )


@dataclass(frozen=True)
class ChargeRow:
    charge: Charge
    account: Account
    vendor_name: str | None


@dataclass(frozen=True)
class Totals:
    charges: int
    base_minor: int
    waiting_for_rate: int


class ChargeRepository(TenantRepository[Charge]):
    model = Charge

    def known(self, account_id: UUID, fingerprints: Collection[str]) -> set[str]:
        """Which of these charges the account already has."""
        if not fingerprints:
            return set()
        return set(
            self._session.scalars(
                select(Charge.fingerprint).where(
                    Charge.org_id == self._org_id,
                    Charge.account_id == account_id,
                    Charge.fingerprint.in_(fingerprints),
                )
            )
        )

    def add_new(self, rows: Sequence[dict[str, Any]]) -> list[Charge]:
        """A charge the account already has is skipped, even when two imports run at once."""
        if not rows:
            return []
        return list(
            self._session.scalars(
                insert(Charge)
                .on_conflict_do_nothing(constraint="uq_charges_account_id_fingerprint")
                .returning(Charge),
                [{"org_id": self._org_id, **row} for row in rows],
            )
        )

    def between(self, first: date, last: date) -> Sequence[Charge]:
        """Bank charges only: a cash charge already has its receipt."""
        return self._session.scalars(
            self._rows()
            .where(Charge.posted_on.between(first, last), Charge.import_id.is_not(None))
            .order_by(Charge.posted_on, Charge.id)
        ).all()

    def of_import(self, import_id: UUID) -> list[Charge]:
        return list(self._session.scalars(self._rows().where(Charge.import_id == import_id)))

    def needing_rate(
        self, base: Currency, pair: Collection[Currency], first: date, last: date
    ) -> Sequence[Charge]:
        """Charges whose booked value a new rate could change."""
        others = [currency for currency in pair if currency != base]
        if base not in pair or len(others) != 1:
            return []
        return self._session.scalars(
            self._rows()
            .where(Charge.currency == others[0], Charge.posted_on.between(first, last))
            .order_by(Charge.posted_on, Charge.id)
            .with_for_update()
        ).all()

    def valued_in_other_currencies(self, base: Currency) -> Sequence[Charge]:
        """Charges in another currency that already have a booked value."""
        return self._session.scalars(
            self._rows()
            .where(Charge.currency != base.value, Charge.base_amount_minor.is_not(None))
            .order_by(Charge.posted_on, Charge.id)
            .with_for_update()
        ).all()

    def without_value(self) -> list[tuple[str, date]]:
        """The currency and day of every charge that is waiting for a rate."""
        rows = self._session.execute(
            select(Charge.currency, Charge.posted_on)
            .where(Charge.org_id == self._org_id, Charge.base_amount_minor.is_(None))
            .distinct()
        )
        return [(row[0], row[1]) for row in rows]

    def any(self) -> bool:
        return self._session.scalar(select(exists(self._rows()))) or False

    def opened(self, charge_id: UUID) -> ChargeRow | None:
        found = self._session.execute(self._list().where(Charge.id == charge_id)).one_or_none()
        return ChargeRow(*found) if found else None

    def listed(
        self, where: Sequence[ColumnElement[bool]], *, limit: int, cursor: str | None
    ) -> tuple[list[ChargeRow], str | None]:
        """Latest first."""
        query = self._list().where(*where)
        if cursor is not None:
            query = query.where(tuple_(Charge.posted_on, Charge.id) < decode_place(cursor))
        query = query.order_by(Charge.posted_on.desc(), Charge.id.desc()).limit(limit + 1)
        rows = [ChargeRow(*row) for row in self._session.execute(query)]
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1].charge if more else None
        return rows, encode_place(last.posted_on, last.id) if last else None

    def totals(self, where: Sequence[ColumnElement[bool]]) -> Totals:
        """A charge without a rate is counted on its own, and is never added as zero."""
        row = self._session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Charge.base_amount_minor), 0),
                func.count().filter(Charge.base_amount_minor.is_(None)),
            )
            .select_from(Charge)
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
            .where(Charge.org_id == self._org_id, *where)
        ).one()
        return Totals(row[0], int(row[1]), row[2])

    def daily(self, first: date, after: date) -> dict[date, int]:
        """Booked value per day. A charge without a rate is left out, never counted as zero."""
        rows = self._session.execute(
            select(Charge.posted_on, func.sum(Charge.base_amount_minor))
            .where(
                Charge.org_id == self._org_id,
                Charge.posted_on >= first,
                Charge.posted_on < after,
                Charge.base_amount_minor.is_not(None),
            )
            .group_by(Charge.posted_on)
        )
        return {row[0]: int(row[1] or 0) for row in rows}

    def unsplit_total(self, first: date, after: date) -> int:
        """Booked value of the month's charges that no project has yet."""
        split = exists().where(
            SplitSet.org_id == Charge.org_id, SplitSet.charge_id == Charge.id, SplitSet.is_current
        )
        total = self._session.scalar(
            select(func.coalesce(func.sum(Charge.base_amount_minor), 0)).where(
                Charge.org_id == self._org_id,
                Charge.posted_on >= first,
                Charge.posted_on < after,
                ~split,
            )
        )
        return int(total or 0)

    def months(self) -> list[date]:
        month = func.date_trunc("month", Charge.posted_on)
        rows = self._session.scalars(
            select(month).where(Charge.org_id == self._org_id).distinct().order_by(month.desc())
        )
        return [row.date() for row in rows]

    def _list(self) -> Select[Charge, Account, str | None]:
        return (
            self._rows()
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
            .add_columns(Account, Vendor.name)
        )


def has_match(*states: str) -> ColumnElement[bool]:
    return exists().where(
        Match.org_id == Charge.org_id, Match.charge_id == Charge.id, Match.state.in_(states)
    )


def says(text: str, amount_minor: int | None) -> ColumnElement[bool]:
    """Charges whose description, vendor or amount is what was typed."""
    safe = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    found = or_(Charge.description.ilike(f"%{safe}%"), Vendor.name.ilike(f"%{safe}%"))
    if amount_minor is None:
        return found
    return or_(found, func.abs(Charge.amount_minor) == abs(amount_minor))


@dataclass(frozen=True)
class MatchRow:
    """A match with enough about its receipt to show it beside a charge."""

    match: Match
    document_id: UUID
    vendor_name: str | None
    currency: str
    total_minor: int | None


@dataclass(frozen=True)
class ConfirmedPair:
    match: Match
    receipt: Receipt
    charge: Charge


class MatchRepository(TenantRepository[Match]):
    model = Match

    def pair(self, receipt_id: UUID, charge_id: UUID) -> Match | None:
        return self._session.scalar(
            self._rows().where(Match.receipt_id == receipt_id, Match.charge_id == charge_id)
        )

    def confirmed(self) -> list[ConfirmedPair]:
        """What people have decided. Matching learns from these, oldest charge first."""
        rows = self._session.execute(
            self._rows()
            .join(Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id))
            .join(Charge, and_(Charge.org_id == Match.org_id, Charge.id == Match.charge_id))
            .where(Match.state == CONFIRMED)
            .add_columns(Receipt, Charge)
            .order_by(Charge.posted_on, Charge.id)
        )
        return [ConfirmedPair(*row) for row in rows]

    def undecided_and_rejected(self) -> Sequence[Match]:
        return self._session.scalars(
            self._rows().where(Match.state.in_((PROPOSED, REJECTED))).with_for_update()
        ).all()

    def confirmed_amounts(self, charge_id: UUID) -> list[int]:
        return list(
            self._session.scalars(
                select(Match.matched_minor).where(
                    Match.org_id == self._org_id,
                    Match.charge_id == charge_id,
                    Match.state == CONFIRMED,
                )
            )
        )

    def of_receipt(self, receipt_id: UUID, *states: str) -> list[tuple[Match, Charge, Account]]:
        rows = self._session.execute(
            self._rows()
            .join(Charge, and_(Charge.org_id == Match.org_id, Charge.id == Match.charge_id))
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .where(Match.receipt_id == receipt_id, Match.state.in_(states))
            .add_columns(Charge, Account)
            .order_by(Charge.posted_on, Charge.id)
        )
        return [(row[0], row[1], row[2]) for row in rows]

    def of_charges(self, charge_ids: Iterable[UUID]) -> dict[UUID, list[MatchRow]]:
        """Confirmed and proposed matches, by charge."""
        wanted = list(charge_ids)
        if not wanted:
            return {}
        rows = self._session.execute(
            self._rows()
            .join(Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id))
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(Match.charge_id.in_(wanted), Match.state.in_((CONFIRMED, PROPOSED)))
            .add_columns(Receipt.document_id, Vendor.name, Receipt.currency, Receipt.total_minor)
            .order_by(Match.created_at)
        )
        found: dict[UUID, list[MatchRow]] = {}
        for row in rows:
            found.setdefault(row[0].charge_id, []).append(MatchRow(*row))
        return found


class MatchableRepository:
    """Receipts that can have a charge: read, dated, with a total, and not a suspected copy."""

    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def receipts(self) -> list[tuple[Receipt, str | None, list[str] | None]]:
        """Open receipts, and saved ones still waiting for their bank statement."""
        waiting = exists().where(
            Match.org_id == Receipt.org_id,
            Match.receipt_id == Receipt.id,
            Match.state == CONFIRMED,
            Charge.org_id == Match.org_id,
            Charge.id == Match.charge_id,
            Charge.import_id.is_(None),
            Charge.fingerprint.like("waiting:%"),
        )
        query = self._query(approved_too=True).where(or_(Document.status.in_(OPEN), waiting))
        rows = self._session.execute(query)
        return [(row[0], row[1], row[2]) for row in rows]

    def receipt(
        self, receipt_id: UUID, *, approved_too: bool = False
    ) -> tuple[Receipt, str | None, list[str] | None] | None:
        """approved_too: an approved receipt keeps its confirmed match, which an owner may agree
        to work out again with a corrected rate."""
        query = self._query(approved_too=approved_too).where(Receipt.id == receipt_id)
        row = self._session.execute(query).one_or_none()
        return (row[0], row[1], row[2]) if row else None

    def _query(
        self, *, approved_too: bool = False
    ) -> Select[Receipt, str | None, list[str] | None]:
        statuses = (*OPEN, "approved") if approved_too else OPEN
        return (
            select(Receipt, Vendor.name, Vendor.aliases)
            .join(
                Document,
                and_(Document.org_id == Receipt.org_id, Document.id == Receipt.document_id),
            )
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(
                Receipt.org_id == self._org_id,
                Receipt.total_minor.is_not(None),
                Receipt.issued_on.is_not(None),
                Document.status.in_(statuses),
                or_(Document.duplicate_of.is_(None), Document.duplicate_reason == "kept"),
            )
            .order_by(Receipt.id)
        )


class CashRepository:
    """Cash accounts and the receipts paid from them."""

    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def add_account(self, currency: str, name: str) -> Account | None:
        """None when the organization already has a Cash account in this currency. The unique
        index decides, so two requests at once still make one."""
        return self._session.scalar(
            insert(Account)
            .values(org_id=self._org_id, name=name, kind=CASH, currency=currency)
            .on_conflict_do_nothing(
                index_elements=["org_id", "currency"], index_where=Account.kind == CASH
            )
            .returning(Account)
        )

    def account(self, currency: str) -> Account | None:
        return self._session.scalar(
            select(Account).where(
                Account.org_id == self._org_id, Account.kind == CASH, Account.currency == currency
            )
        )

    def receipts(self) -> list[tuple[Receipt, str | None, list[str] | None]]:
        """Receipts confirmed to a cash charge, with their vendor's name and aliases."""
        rows = self._session.execute(
            select(Receipt, Vendor.name, Vendor.aliases)
            .join(Match, and_(Match.org_id == Receipt.org_id, Match.receipt_id == Receipt.id))
            .join(Charge, and_(Charge.org_id == Match.org_id, Charge.id == Match.charge_id))
            .outerjoin(
                Vendor, and_(Vendor.org_id == Receipt.org_id, Vendor.id == Receipt.vendor_id)
            )
            .where(
                Receipt.org_id == self._org_id,
                Match.state == CONFIRMED,
                Charge.import_id.is_(None),
                # Waiting for its statement is not paid in cash.
                Charge.fingerprint.not_like("waiting:%"),
                Receipt.issued_on.is_not(None),
                Receipt.total_minor.is_not(None),
            )
            .order_by(Receipt.id)
        )
        return [(row[0], row[1], row[2]) for row in rows]

    def status_of(self, receipt_id: UUID) -> str | None:
        """The status of a receipt's document."""
        return self._session.scalar(
            select(Document.status)
            .join(
                Receipt,
                and_(Receipt.org_id == Document.org_id, Receipt.document_id == Document.id),
            )
            .where(Receipt.org_id == self._org_id, Receipt.id == receipt_id)
        )
