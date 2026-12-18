"""Statements, exchange rates and matches: everything that changes them, in one place.

Runs inside the caller's transaction, so a change, what follows from it and its history are saved
together. Matching runs here too, straight after whatever could change it. It only proposes.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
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
from app.domain.money import Currency
from app.domain.rates import USABLE_DAYS, Rate, convert, find_rate
from app.domain.statement import ReadStatement
from app.errors import ApiError, not_found
from app.models import Account, Charge, FxRate, Match, Receipt, StatementImport
from app.repositories.bank import (
    CONFIRMED,
    PROPOSED,
    REJECTED,
    ChargeRepository,
    ConfirmedPair,
    ImportRepository,
    MatchableRepository,
    MatchRepository,
    RateRepository,
)
from app.repositories.tenant import lock

# An id, and the row before and after.
type Change = tuple[UUID, dict[str, Any] | None, dict[str, Any] | None]

# How many recent matches tell what an account usually takes as a fee.
FEES_TO_LEARN_FROM = 20
# These have to be settled first, because the match is worked out from them.
MUST_BE_CLEAR = ("total", "currency", "issued_on")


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
        self, session: Session, org_id: UUID, actor_id: UUID | None, base: Currency
    ) -> None:
        self._session = session
        self._org_id = org_id
        self._actor_id = actor_id
        self._base = base
        self.charges = ChargeRepository(session, org_id)
        self.matches = MatchRepository(session, org_id)
        self.rates = RateRepository(session, org_id)
        self._matchable = MatchableRepository(session, org_id)

    def take_turns(self) -> None:
        """The same lock as for receipts: what one person decides changes what others may."""
        lock(self._session, "receipts", self._org_id)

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
        rates = self.rates.all()
        currency = Currency(account.currency)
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

    # Exchange rates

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

    def _use_rate(self, pairs: Sequence[ConfirmedPair], rates: Sequence[Rate]) -> None:
        """An owner agreed to work these confirmed matches out again."""
        history = history_of(self.matches.confirmed())
        for item in pairs:
            found = self._matchable.receipt(item.receipt.id)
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
        settled = {item.receipt.id for item in confirmed}
        receipts = [
            _receipt_facts(*row) for row in self._matchable.receipts() if row[0].id not in settled
        ]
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
            if same_direction(receipt, _charge_facts(charge))
        ]

    # What a person decides

    def confirm(self, receipt: Receipt, checked: Checked, charge_id: UUID) -> Match:
        found = self._matchable.receipt(receipt.id)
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
        for match, _, _ in self.matches.of_receipt(receipt_id, CONFIRMED):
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
