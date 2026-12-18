"""Splits, rules and client statements."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.models import (
    Account,
    AuditEvent,
    Charge,
    ClientStatement,
    ClientStatementLine,
    Match,
    Project,
    Receipt,
    Rule,
    SplitLine,
    SplitSet,
    Vendor,
)
from app.repositories.tenant import TenantRepository

DRAFT, ISSUED, VOIDED = "draft", "issued", "voided"
CASH = "cash"


@dataclass(frozen=True)
class Version:
    split: SplitSet
    lines: list[SplitLine]


class SplitRepository(TenantRepository[SplitSet]):
    model = SplitSet

    def current(self, charge_id: UUID) -> Version | None:
        found = self._session.scalar(
            self._rows().where(SplitSet.charge_id == charge_id, SplitSet.is_current)
        )
        return Version(found, self.lines([found.id])[found.id]) if found else None

    def current_for_update(self, charge_id: UUID) -> SplitSet | None:
        return self._session.scalar(
            self._rows()
            .where(SplitSet.charge_id == charge_id, SplitSet.is_current)
            .with_for_update()
        )

    def versions(self, charge_id: UUID) -> list[Version]:
        """Newest first."""
        sets = self._session.scalars(
            self._rows().where(SplitSet.charge_id == charge_id).order_by(SplitSet.version.desc())
        ).all()
        lines = self.lines([found.id for found in sets])
        return [Version(found, lines[found.id]) for found in sets]

    def version(self, charge_id: UUID, number: int) -> Version | None:
        found = self._session.scalar(
            self._rows().where(SplitSet.charge_id == charge_id, SplitSet.version == number)
        )
        return Version(found, self.lines([found.id])[found.id]) if found else None

    def current_of(self, charge_ids: Iterable[UUID]) -> dict[UUID, Version]:
        wanted = list(charge_ids)
        if not wanted:
            return {}
        sets = self._session.scalars(
            self._rows().where(SplitSet.charge_id.in_(wanted), SplitSet.is_current)
        ).all()
        lines = self.lines([found.id for found in sets])
        return {found.charge_id: Version(found, lines[found.id]) for found in sets}

    def lines(self, set_ids: Sequence[UUID]) -> dict[UUID, list[SplitLine]]:
        """In the order they were written, which is the order of the projects."""
        found: dict[UUID, list[SplitLine]] = {set_id: [] for set_id in set_ids}
        if not set_ids:
            return found
        rows = self._session.scalars(
            select(SplitLine)
            .where(SplitLine.org_id == self._org_id, SplitLine.split_set_id.in_(set_ids))
            .order_by(SplitLine.created_at, SplitLine.id)
        )
        for line in rows:
            found[line.split_set_id].append(line)
        return found

    def next_version(self, charge_id: UUID) -> int:
        last = self._session.scalar(
            select(func.max(SplitSet.version)).where(
                SplitSet.org_id == self._org_id, SplitSet.charge_id == charge_id
            )
        )
        return (last or 0) + 1

    def add_lines(self, lines: Sequence[SplitLine]) -> None:
        for place, line in enumerate(lines):
            line.org_id = self._org_id
            # One microsecond apart, so they come back in the order they were given.
            line.created_at = func.now() + timedelta(microseconds=place)
        self._session.add_all(lines)
        self._session.flush()

    def retire(self, split: SplitSet) -> None:
        self._session.execute(
            update(SplitSet)
            .where(SplitSet.org_id == self._org_id, SplitSet.id == split.id)
            .values(is_current=False)
        )
        self._session.expire(split)

    def make_current(self, split: SplitSet) -> None:
        self._session.execute(
            update(SplitSet)
            .where(SplitSet.org_id == self._org_id, SplitSet.id == split.id)
            .values(is_current=True)
        )
        self._session.expire(split)

    def recent_for_vendor(self, vendor_id: UUID, besides: UUID, count: int) -> list[Version]:
        """The current splits of this vendor's latest charges."""
        sets = self._session.scalars(
            self._rows()
            .join(Charge, and_(Charge.org_id == SplitSet.org_id, Charge.id == SplitSet.charge_id))
            .where(SplitSet.is_current, Charge.vendor_id == vendor_id, Charge.id != besides)
            .order_by(Charge.posted_on.desc(), Charge.id.desc())
            .limit(count)
        ).all()
        lines = self.lines([found.id for found in sets])
        return [Version(found, lines[found.id]) for found in sets]

    def delete_for_charge(self, charge_id: UUID) -> list[SplitSet]:
        """Only for a cash charge that is being removed. Row-level security allows nothing else."""
        sets = self._session.scalars(self._rows().where(SplitSet.charge_id == charge_id)).all()
        ids = [found.id for found in sets]
        if ids:
            for line in self._session.scalars(
                select(SplitLine).where(
                    SplitLine.org_id == self._org_id, SplitLine.split_set_id.in_(ids)
                )
            ):
                self._session.delete(line)
            self._session.flush()
            for found in sets:
                self._session.delete(found)
            self._session.flush()
        return list(sets)


@dataclass(frozen=True)
class ProjectLine:
    """One project's part of a charge, for a project's page or a client statement."""

    line: SplitLine
    split: SplitSet
    charge: Charge
    vendor_name: str | None
    is_cash: bool


class ProjectLineRepository:
    """Current split lines by project and month."""

    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def of_project(self, project_id: UUID, first: date, after: date) -> list[ProjectLine]:
        rows = self._session.execute(
            select(SplitLine, SplitSet, Charge, Vendor.name, Account.kind)
            .join(
                SplitSet,
                and_(SplitSet.org_id == SplitLine.org_id, SplitSet.id == SplitLine.split_set_id),
            )
            .join(Charge, and_(Charge.org_id == SplitSet.org_id, Charge.id == SplitSet.charge_id))
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
            .where(
                SplitLine.org_id == self._org_id,
                SplitLine.project_id == project_id,
                SplitSet.is_current,
                Charge.posted_on >= first,
                Charge.posted_on < after,
            )
            .order_by(Charge.posted_on.desc(), Charge.id.desc())
        )
        return [ProjectLine(row[0], row[1], row[2], row[3], row[4] == CASH) for row in rows]

    def by_ids(self, line_ids: Sequence[UUID]) -> list[ProjectLine]:
        """These lines, whether or not their split is still current. Oldest charge first."""
        if not line_ids:
            return []
        rows = self._session.execute(
            self._joined()
            .where(SplitLine.org_id == self._org_id, SplitLine.id.in_(line_ids))
            .order_by(Charge.posted_on, Charge.id)
        )
        return [ProjectLine(row[0], row[1], row[2], row[3], row[4] == CASH) for row in rows]

    def _joined(self) -> Select[SplitLine, SplitSet, Charge, str | None, str]:
        return (
            select(SplitLine, SplitSet, Charge, Vendor.name, Account.kind)
            .join(
                SplitSet,
                and_(SplitSet.org_id == SplitLine.org_id, SplitSet.id == SplitLine.split_set_id),
            )
            .join(Charge, and_(Charge.org_id == SplitSet.org_id, Charge.id == SplitSet.charge_id))
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .outerjoin(Vendor, and_(Vendor.org_id == Charge.org_id, Vendor.id == Charge.vendor_id))
        )

    def spent(self, project_ids: Sequence[UUID], first: date, after: date) -> dict[UUID, int]:
        if not project_ids:
            return {}
        rows = self._session.execute(
            select(SplitLine.project_id, func.sum(SplitLine.amount_minor))
            .join(
                SplitSet,
                and_(SplitSet.org_id == SplitLine.org_id, SplitSet.id == SplitLine.split_set_id),
            )
            .join(Charge, and_(Charge.org_id == SplitSet.org_id, Charge.id == SplitSet.charge_id))
            .where(
                SplitLine.org_id == self._org_id,
                SplitLine.project_id.in_(project_ids),
                SplitSet.is_current,
                Charge.posted_on >= first,
                Charge.posted_on < after,
            )
            .group_by(SplitLine.project_id)
        )
        return {row[0]: int(row[1]) for row in rows}

    def charges_by_vendor(self, first: date, after: date) -> list[tuple[UUID, date, int]]:
        """Every booked charge with a vendor in these months: vendor, day and booked value."""
        rows = self._session.execute(
            select(Charge.vendor_id, Charge.posted_on, Charge.base_amount_minor).where(
                Charge.org_id == self._org_id,
                Charge.vendor_id.is_not(None),
                Charge.base_amount_minor.is_not(None),
                Charge.posted_on >= first,
                Charge.posted_on < after,
            )
        )
        return [(row[0], row[1], row[2]) for row in rows if row[0] and row[2] is not None]


class RuleRepository(TenantRepository[Rule]):
    model = Rule

    def in_order(self) -> Sequence[Rule]:
        return self._session.scalars(
            self._rows().order_by(Rule.priority, Rule.created_at, Rule.id)
        ).all()

    def vendors(self) -> list[Vendor]:
        """Every vendor, by name, to choose in a rule."""
        return list(
            self._session.scalars(
                select(Vendor).where(Vendor.org_id == self._org_id).order_by(Vendor.name, Vendor.id)
            )
        )

    def unsplit_charges(self, vendor_id: UUID, limit: int) -> list[tuple[Charge, Account]]:
        """This vendor's charges that have no split yet, latest first. A charge takes its vendor
        from a confirmed receipt, or for now from a proposed one."""
        from_receipt = (
            select(Match.id)
            .join(Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id))
            .where(
                Match.org_id == Charge.org_id,
                Match.charge_id == Charge.id,
                Match.state.in_(("proposed", "confirmed")),
                Receipt.vendor_id == vendor_id,
            )
        )
        split = select(SplitSet.id).where(
            SplitSet.org_id == Charge.org_id, SplitSet.charge_id == Charge.id, SplitSet.is_current
        )
        rows = self._session.execute(
            select(Charge, Account)
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .where(
                Charge.org_id == self._org_id,
                or_(Charge.vendor_id == vendor_id, from_receipt.exists()),
                ~split.exists(),
            )
            .order_by(Charge.posted_on.desc(), Charge.id.desc())
            .limit(limit)
        )
        return [(row[0], row[1]) for row in rows]

    def unsplit_without_vendor(self, limit: int) -> list[tuple[Charge, Account]]:
        """Bank charges with no split, no vendor and no receipt proposed or confirmed, latest
        first. Their bank text alone can name a vendor."""
        any_match = select(Match.id).where(
            Match.org_id == Charge.org_id,
            Match.charge_id == Charge.id,
            Match.state.in_(("proposed", "confirmed")),
        )
        split = select(SplitSet.id).where(
            SplitSet.org_id == Charge.org_id, SplitSet.charge_id == Charge.id, SplitSet.is_current
        )
        rows = self._session.execute(
            select(Charge, Account)
            .join(Account, and_(Account.org_id == Charge.org_id, Account.id == Charge.account_id))
            .where(
                Charge.org_id == self._org_id,
                Charge.vendor_id.is_(None),
                Charge.import_id.is_not(None),  # never a cash charge
                ~any_match.exists(),
                ~split.exists(),
            )
            .order_by(Charge.posted_on.desc(), Charge.id.desc())
            .limit(limit)
        )
        return [(row[0], row[1]) for row in rows]

    def for_vendor(self, vendor_id: UUID, *, enabled_only: bool = True) -> list[Rule]:
        query = self._rows().where(Rule.conditions["vendor_id"].astext == str(vendor_id))
        if enabled_only:
            query = query.where(Rule.enabled)
        return list(self._session.scalars(query.order_by(Rule.priority, Rule.created_at, Rule.id)))


@dataclass(frozen=True)
class HeldLine:
    """A split line that an issued statement holds, so it can't change."""

    split_line_id: UUID
    statement: ClientStatement
    project_name: str


class StatementRepository(TenantRepository[ClientStatement]):
    model = ClientStatement

    def of_project(self, project_id: UUID) -> Sequence[ClientStatement]:
        return self._session.scalars(
            self._rows()
            .where(ClientStatement.project_id == project_id)
            .order_by(ClientStatement.period.desc(), ClientStatement.created_at.desc())
        ).all()

    def draft_for(self, project_id: UUID, period: date) -> ClientStatement | None:
        return self._session.scalar(
            self._rows().where(
                ClientStatement.project_id == project_id,
                ClientStatement.period == period,
                ClientStatement.state == DRAFT,
            )
        )

    def line_ids(self, statement_id: UUID) -> list[UUID]:
        return list(
            self._session.scalars(
                select(ClientStatementLine.split_line_id)
                .where(
                    ClientStatementLine.org_id == self._org_id,
                    ClientStatementLine.statement_id == statement_id,
                )
                .order_by(ClientStatementLine.created_at, ClientStatementLine.id)
            )
        )

    def add_lines(self, statement_id: UUID, split_line_ids: Sequence[UUID]) -> None:
        self._session.add_all(
            ClientStatementLine(org_id=self._org_id, statement_id=statement_id, split_line_id=line)
            for line in split_line_ids
        )
        self._session.flush()

    def held(self, split_line_ids: Iterable[UUID]) -> list[HeldLine]:
        """Which of these lines an issued statement holds."""
        wanted = list(split_line_ids)
        if not wanted:
            return []
        rows = self._session.execute(
            select(ClientStatementLine.split_line_id, ClientStatement, Project.name)
            .join(
                ClientStatement,
                and_(
                    ClientStatement.org_id == ClientStatementLine.org_id,
                    ClientStatement.id == ClientStatementLine.statement_id,
                ),
            )
            .join(
                Project,
                and_(
                    Project.org_id == ClientStatement.org_id,
                    Project.id == ClientStatement.project_id,
                ),
            )
            .where(
                ClientStatementLine.org_id == self._org_id,
                ClientStatementLine.split_line_id.in_(wanted),
                ClientStatement.state == ISSUED,
            )
        )
        return [HeldLine(row[0], row[1], row[2]) for row in rows]

    def forget_voided(self, split_line_ids: Sequence[UUID]) -> list[tuple[UUID, UUID]]:
        """A voided statement's mention of lines that are being removed. Returns what was there."""
        if not split_line_ids:
            return []
        voided = aliased(ClientStatement)
        lines = self._session.scalars(
            select(ClientStatementLine)
            .join(
                voided,
                and_(
                    voided.org_id == ClientStatementLine.org_id,
                    voided.id == ClientStatementLine.statement_id,
                ),
            )
            .where(
                ClientStatementLine.org_id == self._org_id,
                ClientStatementLine.split_line_id.in_(split_line_ids),
                voided.state == VOIDED,
            )
        ).all()
        gone = [(line.statement_id, line.split_line_id) for line in lines]
        for line in lines:
            self._session.delete(line)
        self._session.flush()
        return gone

    def taken_line_ids(self, besides: UUID) -> set[UUID]:
        """Lines already on another issued statement."""
        return set(
            self._session.scalars(
                select(ClientStatementLine.split_line_id)
                .join(
                    ClientStatement,
                    and_(
                        ClientStatement.org_id == ClientStatementLine.org_id,
                        ClientStatement.id == ClientStatementLine.statement_id,
                    ),
                )
                .where(
                    ClientStatementLine.org_id == self._org_id,
                    ClientStatement.state == ISSUED,
                    ClientStatement.id != besides,
                )
            )
        )


def last_event(session: Session, org_id: UUID, entity_id: UUID, action: str) -> AuditEvent | None:
    """The latest time this happened to this row."""
    return session.scalar(
        select(AuditEvent)
        .where(
            AuditEvent.org_id == org_id,
            AuditEvent.entity_id == entity_id,
            AuditEvent.action == action,
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(1)
    )
