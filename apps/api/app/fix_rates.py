"""Find bank charges valued with a wrong exchange rate, such as one typed the wrong way round.

    uv run python -m app.fix_rates            lists them, changes nothing
    uv run python -m app.fix_rates --apply    corrects the unconfirmed ones, lists the rest
    ... --apply --confirmed CHARGE_ID          also corrects that confirmed one: the owner agreed

A charge is wrong when its booked value is more than 20% away from the value at the rate service's
rate for its date. Unconfirmed charges are valued again with the service's rate, with an audit event
and their split following. Confirmed ones are only listed: an owner decides about those, and a
confirmed charge is corrected only when it is named, its match worked out again.

It runs with the owner's database URL, because it looks at every organization. Sample companies
are left alone: they keep their made-up rates.
"""

import argparse
import sys
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.bank import Bank
from app.config import MigrationSettings, SetupError, load, load_settings
from app.db import parse_url
from app.domain.money import Currency, show_money
from app.domain.rates import BELIEVABLE, convert, find_rate
from app.fx import BLENDED, SBP, RateFinder, rate_finder
from app.models import Organization


@dataclass(frozen=True)
class Finding:
    charge_id: UUID
    org_name: str
    description: str
    posted_on: str
    amount: str
    booked: str
    should_be: str
    rate: str
    confirmed: bool
    corrected: bool


def review(
    session: Session,
    finder: RateFinder,
    *,
    apply: bool,
    confirmed: frozenset[UUID] | set[UUID] = frozenset(),
) -> list[Finding]:
    found: list[Finding] = []
    organizations = session.scalars(select(Organization).order_by(Organization.name)).all()
    for organization in organizations:
        if getattr(organization, "is_sample", False):
            continue
        base = Currency(organization.base_currency)
        bank = Bank(session, organization.id, None, base, finder)
        foreign = bank.charges.valued_in_other_currencies(base)
        if not foreign:
            continue
        bank.fetch_rates(
            ((Currency(c.currency), base, c.posted_on) for c in foreign), ignore_typed=True
        )
        fetched = [rate for rate in bank.rates.all() if rate.source in (SBP, BLENDED)]
        decided = {item.charge.id for item in bank.matches.confirmed()}
        for charge in foreign:
            currency = Currency(charge.currency)
            service = find_rate(fetched, currency, base, charge.posted_on)
            if service is None or charge.base_amount_minor is None:
                continue
            should_be = convert(charge.amount_minor, service, currency)
            if _close(charge.base_amount_minor, should_be):
                continue
            mine = charge.id in decided
            fix = apply and (not mine or charge.id in confirmed)
            if fix and mine:
                bank.revalue_confirmed(charge, service)
            elif fix:
                bank.revalue(charge, service)
            found.append(
                Finding(
                    charge_id=charge.id,
                    org_name=organization.name,
                    description=charge.description,
                    posted_on=str(charge.posted_on),
                    amount=show_money(charge.amount_minor, currency),
                    booked=show_money(charge.base_amount_minor, base),
                    should_be=show_money(should_be, base),
                    rate=f"{service.rate} on {service.on} ({service.source})",
                    confirmed=mine,
                    corrected=fix,
                )
            )
    return found


def _close(booked: int, should_be: int) -> bool:
    if should_be == 0:
        return booked == 0
    ratio = Decimal(booked) / Decimal(should_be)
    return 1 / BELIEVABLE <= ratio <= BELIEVABLE


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="correct the unconfirmed charges")
    parser.add_argument(
        "--confirmed",
        action="append",
        type=UUID,
        default=[],
        metavar="CHARGE_ID",
        help="with --apply, also correct this confirmed charge: only when the owner agreed",
    )
    arguments = parser.parse_args()
    apply, confirmed = arguments.apply, set(arguments.confirmed)
    try:
        owner_url = load(MigrationSettings).migration_database_url.get_secret_value()
        url = parse_url(owner_url, "MIGRATION_DATABASE_URL")
        finder = rate_finder(load_settings().fx_rates_url)
    except SetupError as problem:
        sys.exit(f"\n{problem}\n")
    engine = create_engine(url)
    with Session(engine) as session:
        found = review(session, finder, apply=apply, confirmed=confirmed)
        if apply:
            session.commit()
    engine.dispose()
    if not found:
        print("Every charge's value is within 20% of the rate service's rate.")
        return
    for item in found:
        state = (
            "corrected"
            if item.corrected
            else "CONFIRMED, not changed: the owner decides"
            if item.confirmed
            else "unconfirmed: --apply corrects it"
        )
        print(
            f"{item.org_name} | charge {item.charge_id} | {item.posted_on} {item.description} | "
            f"{item.amount} booked as {item.booked}, should be {item.should_be} at {item.rate} | "
            f"{state}"
        )


if __name__ == "__main__":
    main()
