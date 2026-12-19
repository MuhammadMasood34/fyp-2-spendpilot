"""Money Finder: money the company could recover, found with plain rules. Owners only."""

from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter

from app import audit
from app.context import OrgCaller, OwnerDep
from app.domain.dates import today_in
from app.domain.money import Currency, SignedMoney
from app.domain.money_finder import ChargeFact, Finding, find
from app.repositories.finder import FinderRepository
from app.repositories.tenant import database_now
from app.schemas import FindingCharge, FindingKey, FindingKind, FindingOut, MoneyFinderOut

router = APIRouter(tags=["money finder"])

# How far back to look. Older charges are history, not money still to recover.
LOOK_BACK_DAYS = 183


@router.get("/money-finder")
def money_finder(caller: OwnerDep) -> MoneyFinderOut:
    return _found(caller)


@router.post("/money-finder/dismiss")
def dismiss_finding(body: FindingKey, caller: OwnerDep) -> MoneyFinderOut:
    repository = FinderRepository(caller.session, caller.org_id)
    row = repository.dismiss(body.key, caller.user.id)
    if row is not None:
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="finding.dismissed",
            entity_id=row.id,
            after={"key": body.key},
        )
    return _found(caller)


@router.post("/money-finder/restore")
def restore_finding(body: FindingKey, caller: OwnerDep) -> MoneyFinderOut:
    removed = FinderRepository(caller.session, caller.org_id).restore(body.key)
    if removed is not None:
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="finding.restored",
            entity_id=removed,
            before={"key": body.key},
        )
    return _found(caller)


def _found(caller: OrgCaller) -> MoneyFinderOut:
    repository = FinderRepository(caller.session, caller.org_id)
    today = today_in(caller.timezone, database_now(caller.session))
    charges = repository.charges(today - timedelta(days=LOOK_BACK_DAYS))
    # A sample company's data can be older than today; look back from its newest charge too.
    if caller.is_sample and not charges:
        charges = repository.charges(today - timedelta(days=LOOK_BACK_DAYS * 4))
    findings = find(charges, repository.unbilled())
    dismissed = repository.dismissed()
    by_id = {charge.id: charge for charge in charges}
    out = [_out(finding, by_id, caller, finding.key in dismissed) for finding in findings]
    out.sort(key=lambda item: (item.dismissed, not item.certain, -item.amount.amount_minor))
    return MoneyFinderOut(
        certain_total=_money(
            sum(item.amount.amount_minor for item in out if item.certain and not item.dismissed),
            caller,
        ),
        checking_total=_money(
            sum(
                item.amount.amount_minor for item in out if not item.certain and not item.dismissed
            ),
            caller,
        ),
        findings=out,
    )


def _money(amount_minor: int, caller: OrgCaller) -> SignedMoney:
    return SignedMoney(amount_minor=amount_minor, currency=caller.currency)


# Charges keep the finding's order: a double's first and second, a price rise's latest first,
# and for tools, the one kept first.
def _out(
    finding: Finding, by_id: dict[UUID, ChargeFact], caller: OrgCaller, dismissed: bool
) -> FindingOut:
    charges: list[ChargeFact] = [by_id[item] for item in finding.charge_ids if item in by_id]
    return FindingOut(
        key=finding.key,
        kind=FindingKind(finding.kind),
        certain=finding.certain,
        amount=_money(finding.amount_minor, caller),
        charges=[
            FindingCharge(
                id=charge.id,
                posted_on=charge.posted_on,
                description=charge.description,
                vendor_name=charge.vendor_name,
                amount=SignedMoney(
                    amount_minor=charge.amount_minor, currency=Currency(charge.currency)
                ),
                booked=_money(charge.base_minor, caller),
            )
            for charge in charges
        ],
        project_id=finding.project_id,
        project_name=finding.project_name,
        vendor_names=list(finding.vendor_names),
        tool_kind=finding.tool_kind,
        usual=_money(finding.usual_minor, caller) if finding.usual_minor is not None else None,
        days_apart=finding.days_apart,
        dismissed=dismissed,
    )
