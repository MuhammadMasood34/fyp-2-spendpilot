"""Charges, rates and matches as the API shows them."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.domain.matching import AmountFit, Candidate, VendorFit
from app.domain.money import Currency, SignedMoney
from app.domain.rates import USABLE_DAYS, Rate, dates_to_ask_for
from app.models import Account, Charge, Match
from app.repositories.bank import CONFIRMED, ChargeRow, MatchRow
from app.schemas import (
    AccountOut,
    CashLookalike,
    ChargeBrief,
    ChargeDetail,
    ChargeOut,
    ChargeReceipt,
    ChargeStatus,
    MatchOut,
    MatchReasons,
    MatchState,
    MissingRate,
    RateUsed,
    SplitPanel,
    SplitPart,
)


def money(amount_minor: int, currency: str) -> SignedMoney:
    return SignedMoney(amount_minor=amount_minor, currency=Currency(currency))


def rate_text(rate: Decimal) -> str:
    return format(rate.normalize(), "f")


def account_out(account: Account) -> AccountOut:
    return AccountOut(
        id=account.id,
        name=account.name,
        kind="cash" if account.kind == "cash" else "bank",
        currency=Currency(account.currency),
        last4=account.last4,
        holder_user_id=account.holder_user_id,
        version=account.version,
    )


def rate_used(rate: Rate) -> RateUsed:
    return RateUsed(
        on=rate.on,
        base=rate.base,
        quote=rate.quote,
        rate=rate_text(rate.rate),
        source=rate.source,
    )


def charge_brief(charge: Charge, account: Account) -> ChargeBrief:
    return ChargeBrief(
        id=charge.id,
        posted_on=charge.posted_on,
        description=charge.description,
        amount=money(charge.amount_minor, charge.currency),
        account=account_out(account),
    )


def charge_out(
    row: ChargeRow, matches: Sequence[MatchRow], base: Currency, split: Sequence[SplitPart] = ()
) -> ChargeOut:
    charge = row.charge
    if any(item.match.state == CONFIRMED for item in matches):
        status = ChargeStatus.MATCHED
    else:
        status = ChargeStatus.TO_CONFIRM if matches else ChargeStatus.NO_RECEIPT
    return ChargeOut(
        **charge_brief(charge, row.account).model_dump(),
        vendor_name=row.vendor_name,
        status=status,
        booked=(
            money(charge.base_amount_minor, base) if charge.base_amount_minor is not None else None
        ),
        receipts=[
            ChargeReceipt(
                document_id=item.document_id,
                state=MatchState(item.match.state),
                vendor_name=item.vendor_name,
                total=(
                    money(item.total_minor, item.currency) if item.total_minor is not None else None
                ),
            )
            for item in matches
        ],
        split=list(split),
    )


def charge_detail(
    row: ChargeRow,
    matches: Sequence[MatchRow],
    base: Currency,
    rates: Sequence[Rate],
    *,
    split: Sequence[SplitPart],
    splitting: SplitPanel,
    paid_in_cash: CashLookalike | None,
) -> ChargeDetail:
    charge = row.charge
    used = _rate_behind(charge, base, rates)
    return ChargeDetail(
        **charge_out(row, matches, base, split).model_dump(),
        rate=rate_used(used) if used else None,
        fee=money(charge.fee_minor, charge.currency) if charge.fee_minor else None,
        imported_at=charge.created_at if charge.import_id is not None else None,
        paid_in_cash=paid_in_cash,
        splitting=splitting,
    )


def _rate_behind(charge: Charge, base: Currency, rates: Iterable[Rate]) -> Rate | None:
    """The typed rate this charge was booked with. Rates are never changed or deleted, so a charge
    that kept an older rate still finds it."""
    fits = [
        rate
        for rate in rates
        if rate.rate == charge.fx_rate_used
        and {rate.base, rate.quote} == {Currency(charge.currency), base}
        and charge.posted_on - timedelta(days=USABLE_DAYS) <= rate.on <= charge.posted_on
    ]
    return max(fits, key=lambda rate: (rate.on, rate.added_at), default=None)


def candidate_reasons(candidate: Candidate, receipt_currency: str, charge: Charge) -> MatchReasons:
    found, rate = candidate.reasons, candidate.rate
    return MatchReasons(
        amount=found.amount,
        vendor=found.vendor,
        days=found.days,
        converted=(
            money(found.converted_minor, charge.currency)
            if found.converted_minor is not None
            else None
        ),
        fee=money(found.fee_minor, charge.currency) if found.fee_minor else None,
        fee_bp=found.fee_bp,
        usual_fee=found.usual_fee,
        confident=candidate.confident,
        rate=rate_used(rate) if rate else None,
    )


def match_out(match: Match, charge: Charge, account: Account) -> MatchOut:
    saved: Mapping[str, Any] = match.reasons
    converted, fee = saved["converted_minor"], saved["fee_minor"]
    rate = None
    if match.fx_rate_used is not None and match.fx_rate_date is not None:
        rate = RateUsed(
            on=match.fx_rate_date,
            base=Currency(saved["rate_base"]),
            quote=Currency(saved["rate_quote"]),
            rate=rate_text(match.fx_rate_used),
            source=match.fx_rate_source or "",
        )
    return MatchOut(
        id=match.id,
        state=MatchState(match.state),
        charge=charge_brief(charge, account),
        reasons=MatchReasons(
            amount=AmountFit(saved["amount"]),
            vendor=VendorFit(saved["vendor"]),
            days=saved["days"],
            converted=money(converted, charge.currency) if converted is not None else None,
            fee=money(fee, charge.currency) if fee else None,
            fee_bp=saved["fee_bp"],
            usual_fee=saved["usual_fee"],
            confident=saved["confident"],
            rate=rate,
        ),
    )


def missing_rates(waiting: Iterable[tuple[str, Any]], base: Currency) -> list[MissingRate]:
    """Which rates to type so that no charge is left without a value."""
    days: dict[str, list[Any]] = {}
    for currency, day in waiting:
        days.setdefault(currency, []).append(day)
    return [
        MissingRate(base=base, quote=Currency(currency), dates=dates_to_ask_for(found))
        for currency, found in sorted(days.items())
    ]


def by_id(accounts: Iterable[Account]) -> dict[UUID, Account]:
    return {account.id: account for account in accounts}
