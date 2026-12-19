"""The Overview: one month of spending, what needs a person, and where the money went."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import ColumnElement

from app.context import OwnerDep
from app.domain.dates import today_in
from app.domain.forecast import month_after
from app.domain.money import Currency, Money, SignedMoney
from app.domain.overview import month_to_open, running_totals
from app.models import Charge
from app.repositories.bank import CONFIRMED, PROPOSED, ChargeRepository, has_match
from app.repositories.receipts import BEING_READ, DocumentRepository
from app.repositories.splits import ProjectLineRepository
from app.repositories.tenant import database_now
from app.repositories.work import ProjectRepository
from app.routers.bank import bank_of
from app.schemas import OverviewNeed, OverviewOut, OverviewProject

router = APIRouter(tags=["overview"])

SHOWN_NEEDS = 8


@router.get("/overview")
def get_overview(
    caller: OwnerDep,
    month: Annotated[
        date | None, Query(description="Any day in the month. Empty: the usual one")
    ] = None,
) -> OverviewOut:
    bank = bank_of(caller)
    charges = bank.charges
    today = today_in(caller.timezone, database_now(caller.session))
    with_data = charges.months()
    first = month_to_open(month, today, with_data, sample=caller.is_sample)
    after = month_after(first)
    last_first = (first - timedelta(days=1)).replace(day=1)
    last_day = (
        min(today, after - timedelta(days=1)) if first <= today else first - timedelta(days=1)
    )

    in_month = [Charge.posted_on >= first, Charge.posted_on < after]
    totals = charges.totals(in_month)
    daily = charges.daily(last_first, after)
    base = caller.currency

    needs = _needs(caller, charges, in_month, base)
    projects = [project for project in ProjectRepository(caller.session, caller.org_id).in_order()]
    active = [project for project in projects if project.archived_at is None]
    spent = ProjectLineRepository(caller.session, caller.org_id).spent(
        [project.id for project in projects], first, after
    )
    return OverviewOut(
        month=first,
        months=sorted({*with_data, first}, reverse=True),
        total=SignedMoney(amount_minor=totals.base_minor, currency=base),
        waiting_for_rate=totals.waiting_for_rate,
        running=running_totals(daily, first, last_day),
        last_month=running_totals(daily, last_first, first - timedelta(days=1)),
        needs=needs[0][:SHOWN_NEEDS],
        needs_count=needs[1],
        projects=[
            OverviewProject(
                id=project.id,
                name=project.name,
                color_slot=project.color_slot,
                spent=SignedMoney(amount_minor=spent.get(project.id, 0), currency=base),
                budget=(
                    Money(amount_minor=project.budget_minor, currency=base)
                    if project.budget_minor
                    else None
                ),
            )
            # An archived project still shows when it had spending in this month.
            for project in projects
            if project in active or spent.get(project.id)
        ],
        unassigned=SignedMoney(amount_minor=charges.unsplit_total(first, after), currency=base),
    )


def _needs(
    caller: OwnerDep, charges: ChargeRepository, in_month: list[ColumnElement[bool]], base: Currency
) -> tuple[list[OverviewNeed], int]:
    """Receipts to review come first, then the month's bank charges that have no receipt."""
    rows, _ = DocumentRepository(caller.session, caller.org_id).inbox(
        done=False, limit=100, cursor=None
    )
    found: list[OverviewNeed] = []
    for row in rows:
        document = row.document
        if document.status in BEING_READ:
            continue
        total = (
            SignedMoney(amount_minor=row.total_minor, currency=Currency(row.currency))
            if row.currency is not None and row.total_minor is not None
            else None
        )
        found.append(
            OverviewNeed(
                kind="receipt",
                id=document.id,
                title=row.vendor_name or document.file_name,
                detail=_receipt_detail(document.status, document.duplicate_of, row.match_state),
                amount=total,
            )
        )
    no_receipt = [~has_match(PROPOSED, CONFIRMED), *in_month]
    listed, _ = charges.listed(no_receipt, limit=SHOWN_NEEDS, cursor=None)
    for item in listed:
        charge = item.charge
        found.append(
            OverviewNeed(
                kind="charge",
                id=charge.id,
                title=item.vendor_name or charge.description,
                detail="Bank charge with no receipt",
                amount=(
                    SignedMoney(amount_minor=charge.base_amount_minor, currency=base)
                    if charge.base_amount_minor is not None
                    else SignedMoney(
                        amount_minor=charge.amount_minor, currency=Currency(charge.currency)
                    )
                ),
            )
        )
    count = sum(need.kind == "receipt" for need in found) + charges.totals(no_receipt).charges
    return found, count


def _receipt_detail(status: str, duplicate_of: object, match_state: str | None) -> str:
    if status == "failed":
        return "Couldn't be read"
    if duplicate_of is not None:
        return "Looks like a duplicate receipt"
    if status == "needs_check":
        return "Something on it needs a check"
    if match_state == PROPOSED:
        return "Bank match to confirm"
    return "Ready to approve"
