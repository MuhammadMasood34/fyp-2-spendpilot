"""What Money Finder reads: booked charges, unbilled billable lines, and dismissed findings."""

from datetime import date
from uuid import UUID

from sqlalchemy import and_, delete, exists, select
from sqlalchemy.orm import Session

from app.domain.bank_text import cleaned
from app.domain.money_finder import ChargeFact, UnbilledLine
from app.models import (
    Charge,
    ClientStatement,
    ClientStatementLine,
    FindingDismissal,
    Match,
    Project,
    SplitLine,
    SplitSet,
    Vendor,
)
from app.repositories.bank import CONFIRMED
from app.repositories.splits import ISSUED

BILLABLE = "billable"


def payee_of(vendor_id: UUID | None, description: str, *, from_bank: bool) -> str:
    """Who was paid. A bank's text names the payee the same way each month, matched or not, so
    it comes first; a cash charge only says "Paid in cash", so there the vendor decides."""
    words = cleaned(description) if from_bank else None
    if words:
        return words
    if vendor_id is not None:
        return str(vendor_id)
    return description.strip().lower()


class FinderRepository:
    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def charges(self, since: date) -> list[ChargeFact]:
        """Booked charges from this day on. A charge still waiting for a rate is left out."""
        has_receipt = exists().where(
            Match.org_id == Charge.org_id, Match.charge_id == Charge.id, Match.state == CONFIRMED
        )
        rows = self._session.execute(
            select(Charge, Vendor.name, has_receipt)
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
            .where(
                Charge.org_id == self._org_id,
                Charge.posted_on >= since,
                Charge.base_amount_minor.is_not(None),
            )
        )
        return [
            ChargeFact(
                id=charge.id,
                posted_on=charge.posted_on,
                description=charge.description,
                vendor_name=vendor_name,
                payee=payee_of(
                    charge.vendor_id, charge.description, from_bank=charge.import_id is not None
                ),
                amount_minor=charge.amount_minor,
                currency=charge.currency,
                base_minor=charge.base_amount_minor or 0,
                has_receipt=bool(receipt),
            )
            for charge, vendor_name, receipt in rows
        ]

    def unbilled(self) -> list[UnbilledLine]:
        """Current billable lines on client projects that no issued statement holds."""
        on_issued = exists().where(
            ClientStatementLine.org_id == SplitLine.org_id,
            ClientStatementLine.split_line_id == SplitLine.id,
            ClientStatement.org_id == ClientStatementLine.org_id,
            ClientStatement.id == ClientStatementLine.statement_id,
            ClientStatement.state == ISSUED,
        )
        rows = self._session.execute(
            select(SplitLine.project_id, Project.name, SplitSet.charge_id, SplitLine.amount_minor)
            .join(
                SplitSet,
                and_(SplitSet.org_id == SplitLine.org_id, SplitSet.id == SplitLine.split_set_id),
            )
            .join(
                Project,
                and_(Project.org_id == SplitLine.org_id, Project.id == SplitLine.project_id),
            )
            .where(
                SplitLine.org_id == self._org_id,
                SplitSet.is_current,
                SplitLine.billing == BILLABLE,
                Project.client_id.is_not(None),
                ~on_issued,
            )
        )
        return [UnbilledLine(row[0], row[1], row[2], row[3]) for row in rows]

    def dismissed(self) -> dict[str, FindingDismissal]:
        rows = self._session.scalars(
            select(FindingDismissal).where(FindingDismissal.org_id == self._org_id)
        )
        return {row.key: row for row in rows}

    def dismiss(self, key: str, user_id: UUID) -> FindingDismissal | None:
        """None when it was already dismissed."""
        if key in self.dismissed():
            return None
        row = FindingDismissal(org_id=self._org_id, key=key, dismissed_by=user_id)
        self._session.add(row)
        self._session.flush()
        return row

    def restore(self, key: str) -> UUID | None:
        """The removed row's id, or None when it wasn't dismissed."""
        return self._session.scalar(
            delete(FindingDismissal)
            .where(FindingDismissal.org_id == self._org_id, FindingDismissal.key == key)
            .returning(FindingDismissal.id)
        )
