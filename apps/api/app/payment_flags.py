"""The payment check, run over the company's bank payments going out. Plain rules, no AI.

Runs each time Bank check or Home is opened. Flags are saved under a key that stays the same, so a
second run never adds a duplicate, and a person's "This is fine" holds for good. Payments are
compared only with the same company's earlier payments, in its own currency.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from app import audit
from app.context import OrgCaller
from app.domain.file_check import bank_gap
from app.domain.money import Currency, SignedMoney, show_money
from app.domain.payment_check import Payment, find
from app.errors import not_found
from app.repositories.flags import PaymentFlagRepository
from app.repositories.people import OrganizationRepository
from app.repositories.tenant import database_now
from app.simple_schemas import FlagOut

Decision = Literal["fine", "not_ours"]
# Converts a receipt total to the company's currency on a day, or None without a rate.
type Estimate = Callable[[int, Currency, date], int | None]


@dataclass(frozen=True)
class Outgoing:
    """One bank payment going out, as Bank check shows it."""

    charge_id: UUID
    on: date
    seller: str
    """The bank's own text, cleaned: the same seller reads the same way each month."""
    name: str
    amount_minor: int
    currency: str


class PaymentFlags:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.base = caller.currency
        self.repo = PaymentFlagRepository(caller.session, caller.org_id)

    def show(self, amount_minor: int) -> str:
        return show_money(amount_minor, self.base)

    def run(self, outgoing: Sequence[Outgoing], estimate: Estimate) -> list[FlagOut]:
        """Finds and saves flags, then returns the ones to show: open ones still found, and the
        ones a person said were not ours."""
        own = [item for item in outgoing if item.amount_minor > 0 and item.currency == self.base]
        found = find(
            [
                Payment(item.charge_id, item.on, item.seller.lower(), item.name, item.amount_minor)
                for item in own
            ],
            self.show,
            self._bank_gaps(own, estimate),
        )
        self.repo.save(found)
        keys = {flag.key for flag in found}
        by_charge = {item.charge_id: item for item in outgoing}
        names = self._names()
        shown: list[FlagOut] = []
        for row in self.repo.all():
            if row.state == "fine" or (row.state == "open" and row.key not in keys):
                continue
            charge = by_charge.get(row.charge_id)
            if charge is None:
                continue
            shown.append(
                FlagOut(
                    id=row.id,
                    charge_id=row.charge_id,
                    on=charge.on,
                    name=charge.name,
                    amount=SignedMoney(amount_minor=charge.amount_minor, currency=self.base),
                    words=row.words,
                    state="open" if row.state == "open" else "not_ours",
                    decided_by=names.get(row.decided_by) if row.decided_by else None,
                )
            )
        shown.sort(key=lambda item: (item.state != "open", -item.on.toordinal()))
        return shown

    def _bank_gaps(self, own: Sequence[Outgoing], estimate: Estimate) -> dict[UUID, str]:
        """Rule 5, the same test as the receipt check: the bank took a different amount than the
        receipt matched to it, after the exchange rate and card fee."""
        totals = self.repo.receipt_totals([item.charge_id for item in own])
        gaps: dict[UUID, str] = {}
        for item in own:
            if item.charge_id not in totals:
                continue
            total, currency = totals[item.charge_id]
            converted = currency != item.currency
            expected = estimate(total, Currency(currency), item.on) if converted else total
            if (
                expected is None
                or bank_gap(expected, item.amount_minor, converted=converted) is None
            ):
                continue
            gaps[item.charge_id] = (
                f"The bank took {self.show(item.amount_minor)}, but the receipt comes to about "
                f"{self.show(expected)}"
                + (" at that day's rate, with up to 6% card fee." if converted else ".")
            )
        return gaps

    def _names(self) -> dict[UUID, str]:
        return dict(OrganizationRepository(self.session).people(self.caller.org_id))

    def decide(self, flag_id: UUID, decision: Decision) -> None:
        """ "This is fine" clears the flag for good. "Not ours" keeps it marked and off client
        bills. Who decided is saved, with an audit event."""
        row = self.repo.one(flag_id)
        if row is None:
            raise not_found("flag")
        before = audit.snapshot(row)
        row.state = decision
        row.decided_by = self.caller.user.id
        row.decided_at = database_now(self.session)
        row.version += 1
        self.session.flush()
        audit.record(
            self.session,
            org_id=self.caller.org_id,
            actor_id=self.caller.user.id,
            action=f"payment_flag.{decision}",
            entity_id=row.id,
            before=before,
            after=audit.snapshot(row),
        )

    def not_ours(self) -> set[UUID]:
        return self.repo.not_ours()
