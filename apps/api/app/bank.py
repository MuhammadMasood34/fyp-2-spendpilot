"""Statements, exchange rates and matches: everything that changes them, in one place.

Runs inside the caller's transaction, so a change, what follows from it and its history are saved
together. Matching runs here too, straight after whatever could change it. It only proposes.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from statistics import median_low
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app import audit
from app.domain.checks import Checked
from app.domain.matching import (
    DAYS_AFTER,
    DAYS_BEFORE,
    AmountFit,
    Candidate,
    ChargeFacts,
    History,
    ReceiptFacts,
    has_room,
    propose,
    rank,
    same_direction,
    score_pair,
)
from app.domain.money import Currency, SignedMoney
from app.domain.rates import USABLE_DAYS, Rate, convert, find_rate, missing_days
from app.domain.statement import ReadStatement
from app.errors import ApiError, not_found
from app.fx import BLENDED, SBP, RateFinder
from app.models import Account, Charge, FxRate, Match, Receipt, StatementImport
from app.repositories.bank import (
    CONFIRMED,
    PROPOSED,
    REJECTED,
    AccountRepository,
    CashRepository,
    ChargeRepository,
    ConfirmedPair,
    ImportRepository,
    MatchableRepository,
    MatchRepository,
    RateRepository,
)
from app.repositories.tenant import take_turns, taking_turns
from app.splits import SplitBook

# An id, and the row before and after.
type Change = tuple[UUID, dict[str, Any] | None, dict[str, Any] | None]
# A rate that is needed: one currency, the other, and the day.
type Wanted = tuple[Currency, Currency, date]

# How many recent matches tell what an account usually takes as a fee.
FEES_TO_LEARN_FROM = 20
# These have to be settled first, because the match is worked out from them.
MUST_BE_CLEAR = ("total", "currency", "issued_on")
PAID_IN_CASH = "Paid in cash"
# A receipt saved before its bank payment is on a statement. It is booked like cash, from its own
# total at that day's rate, until the statement arrives and a person moves it to the bank payment.
NOT_ON_STATEMENT = "Not on the bank statement yet"
WAITING = "waiting:"
APPROVED = "approved"


@dataclass(frozen=True)
class RatePlan:
    """What adding a rate would do, worked out before anything changes."""

    fills: list[Charge]
    changes: list[Charge]
    confirmed: list[ConfirmedPair]
    confirmed_charges: list[Charge]
    replaces: Rate | None

    @property
    def confirmed_count(self) -> int:
        """Confirmed matches worked out with another rate. Only an owner can change them."""
        return len(
            {pair.charge.id for pair in self.confirmed}
            | {charge.id for charge in self.confirmed_charges}
        )


class Bank:
    """One organization's bank side. actor_id is None when the worker is acting."""

    def __init__(
        self,
        session: Session,
        org_id: UUID,
        actor_id: UUID | None,
        base: Currency,
        finder: RateFinder | None = None,
    ) -> None:
        self._session = session
        # Nothing is fetched without one, or with one that has no source (tests).
        self._finder = finder if finder and finder.on else None
        self._org_id = org_id
        self._actor_id = actor_id
        self._base = base
        self.charges = ChargeRepository(session, org_id)
        self.matches = MatchRepository(session, org_id)
        self.rates = RateRepository(session, org_id)
        self._accounts = AccountRepository(session, org_id)
        self._matchable = MatchableRepository(session, org_id)
        self.splits = SplitBook(session, org_id, actor_id, base)
        self._cash = CashRepository(session, org_id)

    def take_turns(self, also: Iterable[Wanted] = ()) -> None:
        """The same lock as for receipts: what one person decides changes what others may.

        Rates are fetched before it and never while it is held, so nobody waits on it while the
        rates service answers. also: what this request will need for what it is about to add."""
        fetched = []
        if self._finder is not None:
            fetched = self._fetched([*self.wanted_for(self._unsettled()), *also])
        take_turns(self._session, self._org_id)
        self.save_rates(fetched)

    # Statements

    def import_statement(
        self, account: Account, read: ReadStatement, titles: Sequence[str], sha256: str
    ) -> tuple[StatementImport | None, int]:
        """Save what is new. Returns the import, and how many rows the account already had."""
        known = self.charges.known(account.id, {row.fingerprint for row in read.rows})
        new = [row for row in read.rows if row.fingerprint not in known]
        if not new:
            return None, len(read.rows)
        saved = ImportRepository(self._session, self._org_id).add(
            StatementImport(
                account_id=account.id,
                file_sha256=sha256,
                mapping={**asdict(read.mapping), "titles": list(titles)},
                row_count=len(read.rows) + len(read.bad),
                new_count=len(new),
            )
        )
        currency = Currency(account.currency)
        self.fetch_rates((currency, self._base, row.posted_on) for row in new)
        rates = self.rates.all()
        rows = []
        for row in new:
            base_minor, rate = self._value(row.amount_minor, currency, row.posted_on, rates)
            rows.append(
                {
                    "account_id": account.id,
                    "import_id": saved.id,
                    "posted_on": row.posted_on,
                    "description": row.description,
                    "amount_minor": row.amount_minor,
                    "currency": account.currency,
                    "base_amount_minor": base_minor,
                    "fx_rate_used": rate,
                    "fingerprint": row.fingerprint,
                }
            )
        added = self.charges.add_new(rows)
        self._record_many("charge.imported", [(c.id, None, audit.snapshot(c)) for c in added])
        self._record("statement.imported", saved.id, after=audit.snapshot(saved))
        return saved, len(read.rows) - len(new)

    def _value(
        self,
        amount_minor: int,
        currency: Currency,
        on: date,
        rates: Sequence[Rate],
    ) -> tuple[int | None, Decimal | None]:
        """What a charge is booked at in the organization's currency. None while nobody knows."""
        if currency == self._base:
            return amount_minor, None
        rate = find_rate(rates, currency, self._base, on)
        if rate is None:
            return None, None
        return convert(amount_minor, rate, currency), rate.rate

    def estimate(self, amount_minor: int, currency: Currency, on: date) -> int | None:
        """What a receipt would be booked at on its own day, before any bank payment."""
        self.fetch_rates([(currency, self._base, on)])
        return self._value(amount_minor, currency, on, self.rates.all())[0]

    # Exchange rates

    def fetch_rates(
        self, wanted: Iterable[tuple[Currency, Currency, date]], *, ignore_typed: bool = False
    ) -> int:
        """Fetch the rates no saved rate covers yet. Returns how many were saved.

        ignore_typed: count only fetched rates as cover, to check typed ones against them.
        """
        return self.save_rates(self._fetched(wanted, ignore_typed=ignore_typed))

    def _fetched(self, wanted: Iterable[Wanted], *, ignore_typed: bool = False) -> list[Rate]:
        """Ask the service for what no saved rate covers yet. Saves nothing. Never while this
        company's lock is held: see take_turns."""
        if self._finder is None or taking_turns(self._session):
            return []
        saved = self.rates.all()
        if ignore_typed:
            saved = [rate for rate in saved if rate.source in (SBP, BLENDED)]
        missing = missing_days(saved, wanted)
        return self._finder.fetch(missing) if missing else []

    def fetch_rates_for(self, receipts: Iterable[ReceiptFacts]) -> int:
        return self.fetch_rates(self.wanted_for(receipts)) if self._finder else 0

    def wanted_for(self, receipts: Iterable[ReceiptFacts | tuple[Currency, date]]) -> list[Wanted]:
        """What matching these receipts, and valuing waiting charges, needs: each receipt against
        every account currency on the days its charge could be posted, up to today. A receipt not
        saved yet is given as its currency and date."""
        today = datetime.now(UTC).date() + timedelta(days=1)  # Ahead of every time zone
        currencies = {Currency(account.currency) for account in self._accounts.in_order()}
        wanted = [
            (Currency(currency), self._base, day) for currency, day in self.charges.without_value()
        ]
        for receipt in receipts:
            if isinstance(receipt, ReceiptFacts):
                currency, issued_on = receipt.currency, receipt.issued_on
            else:
                currency, issued_on = receipt
            first = issued_on - timedelta(days=DAYS_BEFORE)
            last = min(issued_on + timedelta(days=DAYS_AFTER), today)
            days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
            wanted += [(currency, other, day) for other in currencies for day in days]
        return wanted

    def valuing(self, receipt: ReceiptFacts | None) -> list[Wanted]:
        """The rate that values a receipt itself, as when it was paid in cash."""
        return [] if receipt is None else [(receipt.currency, self._base, receipt.issued_on)]

    def revalue(self, charge: Charge, rate: Rate) -> None:
        """Value a charge with this rate, as when a wrong one is corrected."""
        self._set_values([charge], [rate])

    def revalue_confirmed(self, charge: Charge, rate: Rate) -> None:
        """An owner agreed: value a confirmed charge with this rate, and work its match out again,
        as when they tick "update confirmed" on a new rate. Every earlier event stays."""
        pairs = [item for item in self.matches.confirmed() if item.charge.id == charge.id]
        self._set_values([charge], [rate])
        self._use_rate(pairs, [rate])

    def recent_rate(self, base: Currency, quote: Currency, on: date) -> Rate | None:
        """What a typed rate is compared with, turned to the same direction: the fetched rate
        nearest that date, else the service's latest, else the nearest typed one."""
        saved = [rate for rate in self.rates.all() if {rate.base, rate.quote} == {base, quote}]

        def nearest(rates: Iterable[Rate]) -> Rate | None:
            return min(
                rates,
                key=lambda rate: (abs((rate.on - on).days), -rate.added_at.timestamp()),
                default=None,
            )

        found = nearest(rate for rate in saved if rate.source in (SBP, BLENDED))
        if found is None and self._finder is not None and not taking_turns(self._session):
            found = self._finder.latest(base, quote)
        found = found or nearest(saved)
        if found is None or found.base == base:
            return found
        return replace(found, base=base, quote=quote, rate=1 / found.rate)

    def save_rates(self, fetched: Iterable[Rate]) -> int:
        """Keep each fetched rate once, then value the charges that were waiting for one."""
        have = {(rate.on, rate.base, rate.quote, rate.source) for rate in self.rates.all()}
        new: dict[tuple[date, Currency, Currency, str], Rate] = {}
        for rate in fetched:
            key = (rate.on, rate.base, rate.quote, rate.source)
            if key not in have:
                new.setdefault(key, rate)
        if not new:
            return 0
        rows = [
            self.rates.add(
                FxRate(
                    on=rate.on,
                    base=rate.base.value,
                    quote=rate.quote.value,
                    rate=rate.rate,
                    source=rate.source,
                )
            )
            for rate in new.values()
        ]
        self._record_many("rate.fetched", [(row.id, None, audit.snapshot(row)) for row in rows])
        rates = self.rates.all()
        waiting: list[Charge] = []
        for pair in {frozenset((rate.base, rate.quote)) for rate in new.values()}:
            days = [rate.on for rate in new.values() if {rate.base, rate.quote} == pair]
            last = max(days) + timedelta(days=USABLE_DAYS)
            for charge in self.charges.needing_rate(self._base, pair, min(days), last):
                if charge.base_amount_minor is None and find_rate(
                    rates, Currency(charge.currency), self._base, charge.posted_on
                ):
                    waiting.append(charge)
        if waiting:
            self._set_values(waiting, rates)
        return len(rows)

    def plan_rate(self, new: Rate) -> RatePlan:
        rates = self.rates.all()
        after = [*rates, new]
        last = new.on + timedelta(days=USABLE_DAYS)
        pair = {new.base, new.quote}
        confirmed = self.matches.confirmed()
        decided = {item.charge.id for item in confirmed}
        fills: list[Charge] = []
        changes: list[Charge] = []
        kept: list[Charge] = []
        for charge in self.charges.needing_rate(self._base, pair, new.on, last):
            if find_rate(after, Currency(charge.currency), self._base, charge.posted_on) is not new:
                continue
            if charge.base_amount_minor is None:
                fills.append(charge)
            elif charge.fx_rate_used != new.rate:
                (kept if charge.id in decided else changes).append(charge)
        crossed = [
            item
            for item in confirmed
            if {Currency(item.receipt.currency), Currency(item.charge.currency)} == pair
            and new.on <= item.charge.posted_on <= last
            and item.match.fx_rate_used != new.rate
            and find_rate(after, new.base, new.quote, item.charge.posted_on) is new
        ]
        replaces = find_rate(
            [rate for rate in rates if rate.on == new.on], new.base, new.quote, new.on
        )
        return RatePlan(fills, changes, crossed, kept, replaces)

    def add_rate(self, new: Rate, plan: RatePlan, *, update_confirmed: bool) -> FxRate:
        row = self.rates.add(
            FxRate(
                on=new.on,
                base=new.base.value,
                quote=new.quote.value,
                rate=new.rate,
                source=new.source,
            )
        )
        self._record("rate.added", row.id, after=audit.snapshot(row))
        changing = [*plan.fills, *plan.changes]
        if update_confirmed:
            changing += plan.confirmed_charges
        rates = self.rates.all()
        self._set_values(changing, rates)
        if update_confirmed:
            self._use_rate(plan.confirmed, rates)
        return row

    def _set_values(self, charges: Iterable[Charge], rates: Sequence[Rate]) -> None:
        charges = list(charges)
        changes = []
        for charge in charges:
            before = audit.snapshot(charge)
            value = self._value(
                charge.amount_minor, Currency(charge.currency), charge.posted_on, rates
            )
            charge.base_amount_minor, charge.fx_rate_used = value
            changes.append((charge.id, before, audit.snapshot(charge)))
        self._session.flush()
        self._record_many("charge.valued", changes)
        for charge in charges:
            self.splits.follow(charge)

    def _use_rate(self, pairs: Sequence[ConfirmedPair], rates: Sequence[Rate]) -> None:
        """An owner agreed to work these confirmed matches out again."""
        history = history_of(self.matches.confirmed())
        for item in pairs:
            found = self._matchable.receipt(item.receipt.id, approved_too=True)
            if found is None:
                continue
            candidate = score_pair(
                _receipt_facts(*found), _charge_facts(item.charge), rates, history
            )
            before, charge_before = audit.snapshot(item.match), audit.snapshot(item.charge)
            _fill(item.match, candidate, item.charge.amount_minor)
            item.charge.fee_minor = candidate.reasons.fee_minor
            self._session.flush()
            self._record("match.rate_changed", item.match.id, before, audit.snapshot(item.match))
            self._record(
                "charge.fee_changed", item.charge.id, charge_before, audit.snapshot(item.charge)
            )

    # Matching

    def run_matching(self) -> None:
        """Propose the best set of pairs among what nobody has decided yet.

        Running it again changes nothing. A pair that a person confirmed or turned down is left
        alone. Only what really differs is written, so the history stays readable.
        """
        confirmed = self.matches.confirmed()
        receipts = self._unsettled(confirmed)
        self.fetch_rates_for(receipts)
        open_rows = self.matches.undecided_and_rejected()
        turned_down = {(m.receipt_id, m.charge_id) for m in open_rows if m.state == REJECTED}
        old = {(m.receipt_id, m.charge_id): m for m in open_rows if m.state == PROPOSED}
        free = self._free_charges(receipts, confirmed)
        found = propose(
            receipts,
            free,
            self.rates.all(),
            history_of(confirmed),
            turned_down,
        )
        wanted = {(item.receipt_id, item.charge_id): item for item in found}

        gone = [match for pair, match in old.items() if pair not in wanted]
        self._record_auto("match.withdrawn", [(m.id, audit.snapshot(m), None) for m in gone])
        for proposal in gone:
            self._session.delete(proposal)
        self._session.flush()

        amounts = {charge.id: charge.amount_minor for charge in free}
        changed: list[Change] = []
        new: list[Match] = []
        for pair, candidate in wanted.items():
            match = old.get(pair)
            if match is None:
                new.append(self._made(candidate, PROPOSED, amounts[candidate.charge_id]))
                continue
            before, reasons = audit.snapshot(match), match.reasons
            _fill(match, candidate, amounts[candidate.charge_id])
            if audit.snapshot(match) != before or match.reasons != reasons:
                changed.append((match.id, before, audit.snapshot(match)))
        self._session.add_all(new)
        self._session.flush()
        self._record_auto("match.proposed", [(m.id, None, audit.snapshot(m)) for m in new])
        self._record_auto("match.updated", changed)

    def _free_charges(
        self, receipts: Sequence[ReceiptFacts], confirmed: Sequence[ConfirmedPair]
    ) -> list[ChargeFacts]:
        if not receipts:
            return []
        taken: dict[UUID, list[int]] = defaultdict(list)
        for item in confirmed:
            taken[item.charge.id].append(item.match.matched_minor)
        days = [receipt.issued_on for receipt in receipts]
        near = self.charges.between(
            min(days) - timedelta(days=DAYS_BEFORE), max(days) + timedelta(days=DAYS_AFTER)
        )
        return [_charge_facts(charge) for charge in near if has_room(taken[charge.id])]

    def follow_vendors(self) -> None:
        """A charge shows its receipt's vendor, so it follows when that is corrected."""
        changes = []
        for item in self.matches.confirmed():
            if item.charge.vendor_id != item.receipt.vendor_id:
                before = audit.snapshot(item.charge)
                item.charge.vendor_id = item.receipt.vendor_id
                changes.append((item.charge.id, before, audit.snapshot(item.charge)))
        self._session.flush()
        self._record_many("charge.vendor_changed", changes)

    def _unsettled(self, confirmed: Sequence[ConfirmedPair] | None = None) -> list[ReceiptFacts]:
        """Receipts that matching still works on: every one not confirmed to a charge."""
        confirmed = self.matches.confirmed() if confirmed is None else confirmed
        # A receipt booked while waiting for its statement is still looking for its bank payment.
        settled = {item.receipt.id for item in confirmed if not is_waiting(item.charge)}
        return [
            _receipt_facts(*row) for row in self._matchable.receipts() if row[0].id not in settled
        ]

    def candidates_facts(self, receipt_id: UUID) -> ReceiptFacts | None:
        found = self._matchable.receipt(receipt_id)
        return None if found is None else _receipt_facts(*found)

    def candidates(self, receipt_id: UUID) -> list[Candidate]:
        """Charges a person could choose for this receipt, the likeliest first."""
        found = self._matchable.receipt(receipt_id)
        if found is None:
            return []
        receipt, confirmed = _receipt_facts(*found), self.matches.confirmed()
        charges = self._free_charges([receipt], confirmed)
        return rank(receipt, charges, self.rates.all(), history_of(confirmed))

    def compare(self, receipt_id: UUID, charges: Sequence[Charge]) -> list[Candidate]:
        """Charges that a person searched for, however far away they are."""
        found = self._matchable.receipt(receipt_id)
        if found is None:
            return []
        receipt, history = _receipt_facts(*found), history_of(self.matches.confirmed())
        rates = self.rates.all()
        return [
            score_pair(receipt, _charge_facts(charge), rates, history)
            for charge in charges
            if same_direction(receipt, _charge_facts(charge)) and not is_cash(charge)
        ]

    # What a person decides

    def confirm(
        self, receipt: Receipt, checked: Checked, charge_id: UUID, *, moving: bool = False
    ) -> Match:
        """moving: a saved receipt moves from its waiting booking to its bank payment."""
        found = self._matchable.receipt(receipt.id, approved_too=moving)
        if found is None:
            raise ApiError(
                409, "not_ready", "Settle this receipt's date, total and possible duplicate first."
            )
        if any(name in checked.unsure for name in MUST_BE_CLEAR):
            raise ApiError(
                409, "not_ready", "Check the date, currency and total before confirming the match."
            )
        charge = self.charges.get_for_update(charge_id)
        if charge is None:
            raise not_found("charge")
        if self.matches.of_receipt(receipt.id, CONFIRMED):
            raise ApiError(
                409, "already_matched", "This receipt already has a bank charge. Undo that first."
            )
        if not has_room(self.matches.confirmed_amounts(charge.id)):
            raise ApiError(409, "charge_taken", "Another receipt already belongs to this charge.")
        facts, against = _receipt_facts(*found), _charge_facts(charge)
        if not same_direction(facts, against):
            raise ApiError(422, "wrong_direction", "A refund can't belong to a purchase.")
        history = history_of(self.matches.confirmed())
        candidate = score_pair(facts, against, self.rates.all(), history)
        if candidate.reasons.amount is AmountFit.NO_RATE:
            raise ApiError(
                422, "no_rate", f"No rate for this date. Add the rate for {charge.posted_on} first."
            )
        match = self._decide(candidate, CONFIRMED, charge)
        before = audit.snapshot(charge)
        charge.vendor_id = receipt.vendor_id
        charge.fee_minor = candidate.reasons.fee_minor
        self._session.flush()
        self._record("charge.matched", charge.id, before, audit.snapshot(charge))
        return match

    def reject(self, receipt: Receipt, charge_ids: Sequence[UUID]) -> None:
        """Remember that these don't belong together, so they are not proposed again."""
        found = self._matchable.receipt(receipt.id)
        if found is None:
            raise ApiError(409, "not_ready", "This receipt isn't waiting for a match.")
        history, rates = history_of(self.matches.confirmed()), self.rates.all()
        for charge_id in dict.fromkeys(charge_ids):
            charge = self.charges.get(charge_id)
            if charge is None:
                raise not_found("charge")
            old = self.matches.pair(receipt.id, charge_id)
            if old is not None and old.state == CONFIRMED:
                raise ApiError(409, "already_matched", "Undo the confirmed match first.")
            candidate = score_pair(_receipt_facts(*found), _charge_facts(charge), rates, history)
            self._decide(candidate, REJECTED, charge)

    def undo(self, match: Match) -> None:
        """Take back a decision. Matching then looks at the pair again, like any other."""
        if match.state == CONFIRMED:
            self._refuse_if_approved(match.receipt_id)
            charge = self.charges.get(match.charge_id)
            if charge is not None and is_cash(charge):
                raise ApiError(
                    409, "paid_in_cash", "This receipt was paid in cash. Undo that instead."
                )
            self._reopen(match, "match.undone")
            return
        if match.state != REJECTED:
            raise ApiError(409, "not_decided", "Nobody has decided this match yet.")
        before = audit.snapshot(match)
        match.state, match.decided_by = PROPOSED, None
        self._session.flush()
        self._record("match.rejection_undone", match.id, before, audit.snapshot(match))

    def release(self, receipt_id: UUID) -> None:
        """What the match was worked out from has changed, so a person has to look again."""
        for match, charge, _ in self.matches.of_receipt(receipt_id, CONFIRMED):
            if is_cash(charge):
                # The cash charge was the receipt's own total. It has to be marked again.
                self.undo_cash(receipt_id)
            else:
                self._reopen(match, "match.reopened")

    def _reopen(self, match: Match, action: str) -> None:
        charge = self.charges.get_for_update(match.charge_id)
        assert charge is not None  # noqa: S101 - a foreign key holds it
        before, charge_before = audit.snapshot(match), audit.snapshot(charge)
        match.state, match.decided_by = PROPOSED, None
        charge.vendor_id, charge.fee_minor = None, None
        # It is no longer protected from a rate that was corrected in the meantime.
        charge.base_amount_minor, charge.fx_rate_used = self._value(
            charge.amount_minor, Currency(charge.currency), charge.posted_on, self.rates.all()
        )
        self._session.flush()
        self._record(action, match.id, before, audit.snapshot(match))
        self._record("charge.unmatched", charge.id, charge_before, audit.snapshot(charge))
        self.splits.follow(charge)

    def _refuse_if_approved(self, receipt_id: UUID) -> None:
        if self._cash.status_of(receipt_id) == APPROVED:
            raise ApiError(409, "approved", "This receipt is approved. Undo the approval first.")

    # Cash

    def cash_account(self, currency: Currency) -> Account:
        """The organization's Cash account in this currency, made the first time it is needed.

        A unique index allows one per currency, so two requests at once still make one.
        """
        made = self._cash.add_account(currency.value, f"Cash {currency}")
        if made is not None:
            self._record("account.created", made.id, after=audit.snapshot(made))
            return made
        found = self._cash.account(currency.value)
        assert found is not None  # noqa: S101 - the insert found it there
        return found

    def mark_cash(self, receipt: Receipt, checked: Checked, *, waiting: bool = False) -> Charge:
        """Book the receipt from its own total, as a charge on the Cash account, confirmed to it.

        Pressing it twice gives the same charge: its fingerprint comes from the receipt. waiting
        books it the same way while its bank payment isn't on a statement yet.
        """
        found = self._matchable.receipt(receipt.id)
        if found is None or any(name in checked.unsure for name in MUST_BE_CLEAR):
            raise ApiError(
                409,
                "not_ready",
                "Settle this receipt's date, currency, total and possible duplicate first.",
            )
        mine = self.matches.of_receipt(receipt.id, CONFIRMED)
        if mine:
            charge = mine[0][1]
            if is_cash(charge) and is_waiting(charge) == waiting:
                return charge
            raise ApiError(
                409, "already_matched", "This receipt already has a bank charge. Undo that first."
            )
        facts = _receipt_facts(*found)
        account = self.cash_account(facts.currency)
        self.fetch_rates([(facts.currency, self._base, facts.issued_on)])
        rates = self.rates.all()
        base_minor, rate = self._value(facts.total_minor, facts.currency, facts.issued_on, rates)
        added = self.charges.add_new(
            [
                {
                    "account_id": account.id,
                    "import_id": None,
                    "posted_on": facts.issued_on,
                    "description": NOT_ON_STATEMENT if waiting else PAID_IN_CASH,
                    "amount_minor": facts.total_minor,
                    "currency": facts.currency.value,
                    "base_amount_minor": base_minor,
                    "fx_rate_used": rate,
                    "fingerprint": f"{WAITING if waiting else 'cash:'}{receipt.id}",
                    "vendor_id": receipt.vendor_id,
                }
            ]
        )
        if not added:
            raise ApiError(409, "already_paid_in_cash", "This receipt is already paid in cash.")
        charge = added[0]
        action = "charge.waiting_for_statement" if waiting else "charge.paid_in_cash"
        self._record(action, charge.id, after=audit.snapshot(charge))
        candidate = score_pair(facts, _charge_facts(charge), rates, history_of([]))
        self._decide(replace(candidate, confident=False), CONFIRMED, charge)
        return charge

    def undo_cash(self, receipt_id: UUID, *, moving: bool = False) -> None:
        """Remove the cash charge, its match and its split together. The history keeps them.

        moving is for a waiting receipt that is approved and now moves to its bank payment."""
        if not moving:
            self._refuse_if_approved(receipt_id)
        mine = [row for row in self.matches.of_receipt(receipt_id, CONFIRMED) if is_cash(row[1])]
        if not mine:
            raise ApiError(409, "not_paid_in_cash", "This receipt isn't marked as paid in cash.")
        match, charge, _ = mine[0]
        locked = self.charges.get_for_update(charge.id)
        assert locked is not None  # noqa: S101 - the match holds it
        self.splits.remove_all(locked)
        self._record("match.removed", match.id, audit.snapshot(match), None)
        self._session.delete(match)
        self._session.flush()
        self._record("charge.removed", locked.id, audit.snapshot(locked), None)
        self._session.delete(locked)
        self._session.flush()

    def cash_receipts(self) -> list[tuple[ReceiptFacts, UUID]]:
        """Receipts paid in cash, with their document."""
        return [
            (_receipt_facts(receipt, vendor, aliases), receipt.document_id)
            for receipt, vendor, aliases in self._cash.receipts()
        ]

    def cash_receipt_of(self, document_id: UUID) -> tuple[str | None, SignedMoney] | None:
        """The vendor and total of a receipt paid in cash, by its document."""
        for facts, found in self.cash_receipts():
            if found == document_id:
                return (
                    facts.names[0] if facts.names else None,
                    SignedMoney(amount_minor=facts.total_minor, currency=facts.currency),
                )
        return None

    def cash_lookalikes(self, charges: Sequence[Charge]) -> list[tuple[UUID, Charge]]:
        """Bank charges that fit a receipt paid in cash: document and charge. Only a warning."""
        bank = [_charge_facts(charge) for charge in charges if not is_cash(charge)]
        if not bank:
            return []
        rates, history = self.rates.all(), history_of(self.matches.confirmed())
        by_id = {charge.id: charge for charge in charges}
        found: list[tuple[UUID, Charge]] = []
        for facts, document_id in self.cash_receipts():
            for candidate in rank(facts, bank, rates, history):
                if candidate.can_be_proposed:
                    found.append((document_id, by_id[candidate.charge_id]))
                    break
        return found

    def lookalike_for_cash(self, receipt_id: UUID) -> Charge | None:
        """A bank charge that fits this cash receipt."""
        cash = [facts for facts, _ in self.cash_receipts() if facts.id == receipt_id]
        if not cash:
            return None
        facts = cash[0]
        near = self.charges.between(
            facts.issued_on - timedelta(days=DAYS_BEFORE),
            facts.issued_on + timedelta(days=DAYS_AFTER),
        )
        found = self.cash_lookalikes(list(near))
        return found[0][1] if found else None

    def _decide(self, candidate: Candidate, state: str, charge: Charge) -> Match:
        match = self.matches.pair(candidate.receipt_id, candidate.charge_id)
        before = audit.snapshot(match) if match else None
        if match is None:
            match = self._made(candidate, state, charge.amount_minor)
            self._session.add(match)
        else:
            was_confident = match.reasons.get("confident", False)
            _fill(match, replace(candidate, confident=was_confident), charge.amount_minor)
            match.state = state
        match.decided_by = self._actor_id
        self._session.flush()
        self._record(f"match.{state}", match.id, before, audit.snapshot(match))
        return match

    # Saving

    def _made(self, candidate: Candidate, state: str, amount_minor: int) -> Match:
        match = Match(
            org_id=self._org_id,
            receipt_id=candidate.receipt_id,
            charge_id=candidate.charge_id,
            state=state,
        )
        _fill(match, candidate, amount_minor)
        return match

    def _record(
        self,
        action: str,
        entity_id: UUID,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        self._record_many(action, [(entity_id, before, after)])

    def _record_auto(self, action: str, changes: Sequence[Change]) -> None:
        """The app proposed this by itself, whoever's action made it look."""
        audit.record_many(
            self._session, org_id=self._org_id, actor_id=None, action=action, changes=changes
        )

    def _record_many(
        self,
        action: str,
        changes: Sequence[Change],
    ) -> None:
        audit.record_many(
            self._session,
            org_id=self._org_id,
            actor_id=self._actor_id,
            action=action,
            changes=changes,
        )


def is_cash(charge: Charge) -> bool:
    """Only a cash account's charges come from no statement. The database makes sure."""
    return charge.import_id is None


def is_waiting(charge: Charge) -> bool:
    """Booked from its receipt until the bank payment is on a statement."""
    return charge.import_id is None and charge.fingerprint.startswith(WAITING)


def _fill(match: Match, candidate: Candidate, amount_minor: int) -> None:
    rate = candidate.rate
    match.matched_minor = amount_minor
    match.score = Decimal(candidate.score) / 10_000
    match.reasons = reasons_json(candidate)
    match.fx_rate_used = rate.rate if rate else None
    match.fx_rate_date = rate.on if rate else None
    match.fx_rate_source = rate.source if rate else None


def reasons_json(candidate: Candidate) -> dict[str, Any]:
    rate = candidate.rate
    return {
        **asdict(candidate.reasons),
        "confident": candidate.confident,
        "rate_base": rate.base.value if rate else None,
        "rate_quote": rate.quote.value if rate else None,
    }


def history_of(confirmed: Sequence[ConfirmedPair]) -> History:
    """What people's decisions say about vendors and accounts. Oldest charge first."""
    descriptions: dict[UUID, set[str]] = defaultdict(set)
    last_account: dict[UUID, UUID] = {}
    fees: dict[UUID, list[int]] = defaultdict(list)
    for item in confirmed:
        if is_cash(item.charge):
            continue  # "Paid in cash" teaches nothing about bank text or fees
        vendor_id, reasons = item.receipt.vendor_id, item.match.reasons
        if vendor_id is not None:
            descriptions[vendor_id].add(item.charge.description)
            last_account[vendor_id] = item.charge.account_id
        is_purchase = item.charge.amount_minor > 0
        if is_purchase and reasons["amount"] == AmountFit.CONVERTED:
            fees[item.charge.account_id].append(reasons["fee_bp"])
    usual = {account: median_low(seen[-FEES_TO_LEARN_FROM:]) for account, seen in fees.items()}
    return History(descriptions, last_account, usual)


def _receipt_facts(receipt: Receipt, vendor: str | None, aliases: list[str] | None) -> ReceiptFacts:
    assert receipt.issued_on is not None  # noqa: S101 - the query asks for it
    assert receipt.total_minor is not None  # noqa: S101
    return ReceiptFacts(
        id=receipt.id,
        vendor_id=receipt.vendor_id,
        names=tuple(filter(None, [vendor, *(aliases or [])])),
        issued_on=receipt.issued_on,
        currency=Currency(receipt.currency),
        total_minor=receipt.total_minor,
    )


def _charge_facts(charge: Charge) -> ChargeFacts:
    return ChargeFacts(
        id=charge.id,
        account_id=charge.account_id,
        posted_on=charge.posted_on,
        description=charge.description,
        currency=Currency(charge.currency),
        amount_minor=charge.amount_minor,
    )
