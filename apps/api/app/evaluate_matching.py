"""Scores matching on the samples, and on made-up pairs that nothing was tuned on. Free to run.

Part of make eval, or alone with: make eval ARGS=--matching

The samples hold seven matches, far too few to say much. So 500 more pairs are made up from a fixed
seed, with the things that go wrong in real statements: exchange fees, late posting, cut-off and
unrelated vendor names, refunds, the same vendor twice, missing rates and charges that only look
right. They are matched month by month, and a person is assumed to confirm the right ones.
"""

import json
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median_low
from typing import Any
from uuid import UUID, uuid5

from app.domain.matching import (
    DAYS_AFTER,
    DAYS_BEFORE,
    PROPOSE,
    AmountFit,
    Candidate,
    ChargeFacts,
    History,
    ReceiptFacts,
    VendorFit,
    in_window,
    propose,
    score_pair,
)
from app.domain.money import Currency
from app.domain.rates import Rate, convert, find_rate
from app.domain.statement import read_statement, suggest, table_of

SAMPLES = Path(__file__).parents[3] / "sample-data"
SPACE = UUID(int=2026)
CARD = uuid5(SPACE, "card")
NOW = datetime(2026, 12, 17, tzinfo=UTC)
USD, PKR = Currency.USD, Currency.PKR
# The owner's dates for the made-up rate of 281.5.
SAMPLE_RATES = [
    Rate(day, USD, PKR, Decimal("281.5"), "Sample data", NOW)
    for day in (date(2026, 11, 4), date(2026, 12, 1), date(2026, 12, 8))
]
# Never look at these results to choose a weight. Make another seed for that.
TEST_SEED, PAIRS = 20261217, 500
# A second set, made on 18 December 2026 to check the rule that a match is never confident while
# something else could fit. Nothing is tuned on it either.
NEW_SEED = 20261218
# Added in Phase 4A to check the rule about charges with no rate. Looked at once, never tuned on.
THIRD_SEED = 20261219


@dataclass
class Score:
    name: str
    should: int = 0
    proposed: int = 0
    right: int = 0
    confident: int = 0
    confident_right: int = 0
    wrong: list[dict[str, str]] = field(default_factory=list)
    missed: list[dict[str, str]] = field(default_factory=list)

    @property
    def precision(self) -> float:
        return 100 * self.right / self.proposed if self.proposed else 100.0

    @property
    def recall(self) -> float:
        return 100 * self.right / self.should if self.should else 100.0

    @property
    def confident_precision(self) -> float:
        return 100 * self.confident_right / self.confident if self.confident else 100.0

    def count(
        self,
        found: Sequence[Candidate],
        truth: dict[UUID, UUID],
        receipts: dict[UUID, ReceiptFacts],
        charges: dict[UUID, ChargeFacts],
        rates: Sequence[Rate],
        history: History,
    ) -> None:
        self.should += len(truth)
        chosen = {item.receipt_id: item for item in found}
        for item in found:
            right = truth.get(item.receipt_id) == item.charge_id
            self.proposed += 1
            self.right += right
            self.confident += item.confident
            self.confident_right += item.confident and right
            if not right:
                real = truth.get(item.receipt_id)
                self.wrong.append(
                    {
                        "receipt": _says(receipts[item.receipt_id]),
                        "proposed": _says(charges[item.charge_id]),
                        "right": _says(charges[real]) if real else "no charge at all",
                        "why": f"it scored {item.score / 10_000:.2f}",
                        "confident": "yes" if item.confident else "no",
                    }
                )
        for receipt_id, charge_id in truth.items():
            if receipt_id in chosen:
                continue
            receipt, charge = receipts[receipt_id], charges[charge_id]
            self.missed.append(
                {
                    "receipt": _says(receipt),
                    "charge": _says(charge),
                    "why": why_missed(receipt, charge, rates, history),
                }
            )


def why_missed(
    receipt: ReceiptFacts, charge: ChargeFacts, rates: Sequence[Rate], history: History
) -> str:
    days = (charge.posted_on - receipt.issued_on).days
    if not in_window(receipt, charge):
        return f"posted outside the {DAYS_BEFORE} days before to {DAYS_AFTER} days after"
    pair = score_pair(receipt, charge, rates, history)
    if pair.reasons.amount is AmountFit.NO_RATE:
        return "no rate for this date"
    if pair.reasons.amount is AmountFit.DIFFERENT:
        return "the amount doesn't fit a fee from 0% to 6%"
    if pair.reasons.vendor is VendorFit.DIFFERENT:
        return "nothing in the bank's text points to the vendor"
    if pair.score < PROPOSE:
        return f"scored below {PROPOSE / 10_000:.2f}: a weak name, posted {days} days later"
    return "another receipt or charge fitted better"


def _says(item: ReceiptFacts | ChargeFacts) -> str:
    if isinstance(item, ReceiptFacts):
        minor, when, name = item.total_minor, item.issued_on, item.names[0]
    else:
        minor, when, name = item.amount_minor, item.posted_on, item.description
    return f"{name}, {item.currency} {minor / 100:,.2f}, {when}"


# The samples


def samples() -> Score:
    expected = json.loads((SAMPLES / "expected.json").read_text())["documents"]
    table = table_of((SAMPLES / "bank-statement.csv").read_bytes())
    read = read_statement(table, suggest(table), NOW.date())
    charges = [
        ChargeFacts(
            uuid5(SPACE, row.fingerprint), CARD, row.posted_on, row.description, PKR,
            row.amount_minor,
        )
        for row in read.rows
    ]  # fmt: skip
    receipts, truth = {}, {}
    for item in expected:
        if item["case"].startswith("duplicate_of"):
            continue  # A suspected duplicate waits for a person and is not matched.
        facts = ReceiptFacts(
            uuid5(SPACE, item["id"]),
            uuid5(SPACE, item["vendor"]),
            (item["vendor"],),
            date.fromisoformat(item["date"]),
            Currency(item["currency"]),
            item["total_minor"],
        )
        receipts[facts.id] = facts
        # Two receipts for one payment are matched in Phase 5.
        if item["bank_description"] and item["case"] != "one_payment_two_receipts":
            truth[facts.id] = next(
                charge.id
                for charge in charges
                if charge.description == item["bank_description"]
                and charge.posted_on.isoformat() == item["bank_date"]
            )
    score = Score("The samples")
    found = propose(receipts.values(), charges, SAMPLE_RATES, History())
    by_id = {charge.id: charge for charge in charges}
    score.count(found, truth, receipts, by_id, SAMPLE_RATES, History())
    return score


# Made-up pairs

# fmt: off
_FIRST = (
    "Amber", "Birch", "Cedar", "Delta", "Ember", "Falcon", "Granite", "Harbor", "Indigo",
    "Juniper", "Kestrel", "Lantern", "Maple", "Nimbus", "Orchid", "Pioneer", "Quartz", "Raven",
    "Summit", "Tundra", "Umber", "Violet", "Willow", "Zenith",
)
_SECOND = (
    "Cloud", "Software", "Hosting", "Kitchen", "Coffee House", "Courier", "Print Works", "Books",
    "Analytics", "Mobile", "Stationers", "Pharmacy", "Rides", "Design Studio", "Security",
)
# fmt: on
_CITIES = ("KHI", "LAHORE", "SG", "IE", "ISLAMABAD", "US")


def made_up(seed: int = TEST_SEED, pairs: int = PAIRS) -> Score:
    chance = random.Random(seed)  # noqa: S311 - repeatable on purpose
    names = [f"{one} {two}" for one in _FIRST for two in _SECOND]
    chance.shuffle(names)
    vendors = names[:90]
    rates = _rates(chance)
    title = f"{pairs} made-up pairs" if seed == TEST_SEED else f"{pairs} made-up pairs, seed {seed}"
    score = Score(title)
    history = History()
    confirmed: list[tuple[ReceiptFacts, ChargeFacts, Candidate]] = []
    months = 6
    for month in range(1, months + 1):
        count = pairs // months + (month <= pairs % months)
        receipts, charges, truth = _month(chance, vendors, rates, month, count)
        found = propose(receipts.values(), charges.values(), rates, history)
        score.count(found, truth, receipts, charges, rates, history)
        for receipt_id, charge_id in truth.items():
            receipt, charge = receipts[receipt_id], charges[charge_id]
            pair = score_pair(receipt, charge, rates, history)
            if pair.reasons.amount is not AmountFit.NO_RATE:
                confirmed.append((receipt, charge, pair))
        history = _learned(confirmed)
    return score


def _rates(chance: random.Random) -> list[Rate]:
    """A rate most weeks. Some are missing, as they would be when people type them."""
    rates, value = [], Decimal(281)
    for week in range(30):
        value += Decimal(chance.randint(-150, 170)) / 100
        if chance.random() < 0.93:
            on = date(2026, 1, 1) + timedelta(days=7 * week)
            rates.append(Rate(on, USD, PKR, value, "made up", NOW))
    return rates


def _last_before(rates: list[Rate], day: date) -> Rate:
    return max((rate for rate in rates if rate.on <= day), key=lambda rate: rate.on)


def _month(
    chance: random.Random, vendors: list[str], rates: list[Rate], month: int, count: int
) -> tuple[dict[UUID, ReceiptFacts], dict[UUID, ChargeFacts], dict[UUID, UUID]]:
    receipts: dict[UUID, ReceiptFacts] = {}
    charges: dict[UUID, ChargeFacts] = {}
    truth: dict[UUID, UUID] = {}

    def new_id() -> UUID:
        return UUID(int=chance.getrandbits(128), version=4)

    def add_charge(text: str, on: date, amount: int, account: UUID) -> UUID:
        charge = ChargeFacts(new_id(), account, on, text[:40], PKR, amount)
        charges[charge.id] = charge
        return charge.id

    cards = {CARD: 300, uuid5(SPACE, "second card"): 450}
    while len(truth) < count:
        vendor = chance.choice(vendors)
        issued = date(2026, month, chance.randint(1, 28))
        dollars = chance.random() < 0.5
        total = chance.choice([999, 1900, 2000, 4900, 9900, chance.randint(500, 250_000)])
        total = total if dollars else total * 100
        if chance.random() < 0.05:
            total = -total
        late = chance.choices(range(14), [30, 24, 14, 9, 6, 5, 4, 3, 2, 1, 1, 0.4, 0.3, 0.3])[0]
        posted = issued + timedelta(days=late)
        account = chance.choice(list(cards))
        taken = total
        if dollars:
            # What the bank really did uses the true rate, even when nobody typed it.
            rate = find_rate(rates, USD, PKR, posted) or _last_before(rates, posted)
            plain = convert(total, rate, USD)
            fee_bp = 0 if total < 0 else cards[account] + chance.randint(-20, 20)
            taken = (plain + plain * fee_bp // 10_000) // 100 * 100
        receipt = ReceiptFacts(
            new_id(), uuid5(SPACE, vendor), (vendor,), issued, USD if dollars else PKR, total
        )
        receipts[receipt.id] = receipt
        truth[receipt.id] = add_charge(_bank_text(chance, vendor), posted, taken, account)

        luck = chance.random()
        near = posted + timedelta(days=chance.randint(-2, 2))
        if luck < 0.10:  # Another vendor, nearly the same amount
            other = chance.choice(vendors)
            add_charge(_bank_text(chance, other), near, taken + chance.randint(-90, 90) * 100,
                       account)  # fmt: skip
        elif luck < 0.16:  # The same vendor again, a similar amount, and no receipt
            add_charge(_bank_text(chance, vendor), near, taken * chance.randint(80, 120) // 100,
                       account)  # fmt: skip
        elif luck < 0.22:  # A receipt paid in cash
            paid = chance.randint(10, 900) * 1000
            cash = ReceiptFacts(new_id(), uuid5(SPACE, vendor), (vendor,), issued, PKR, paid)
            receipts[cash.id] = cash
        elif luck < 0.30:  # Something nobody has a receipt for
            add_charge("ATM WITHDRAWAL", near, chance.randint(1, 40) * 100_000, account)
    return receipts, charges, truth


def _bank_text(chance: random.Random, vendor: str) -> str:
    name, city = vendor.upper(), chance.choice(_CITIES)
    kind = chance.random()
    if kind < 0.45:
        return f"{name} {city}"
    if kind < 0.60:
        return f"POS {name[:14].strip()} {city}"
    if kind < 0.75:
        return f"{name.split()[0]}* {chance.choice(['SUBSCRIPTION', 'ORDER', 'USAGE'])}"
    if kind < 0.85:
        return f"{name.replace(' ', '')}.EXAMPLE {city}"
    if kind < 0.93:
        return f"SQ *{name}"
    return f"PDL{chance.randint(1000, 9999)} HOLDINGS {city}"  # Nothing to do with the name


def _learned(confirmed: Sequence[tuple[ReceiptFacts, ChargeFacts, Candidate]]) -> History:
    descriptions: dict[UUID, set[str]] = {}
    accounts: dict[UUID, UUID] = {}
    fees: dict[UUID, list[int]] = {}
    for receipt, charge, pair in sorted(confirmed, key=lambda item: item[1].posted_on):
        assert receipt.vendor_id  # noqa: S101 - every made-up receipt has one
        descriptions.setdefault(receipt.vendor_id, set()).add(charge.description)
        accounts[receipt.vendor_id] = charge.account_id
        if pair.reasons.amount is AmountFit.CONVERTED and charge.amount_minor > 0:
            fees.setdefault(charge.account_id, []).append(pair.reasons.fee_bp or 0)
    usual = {account: median_low(seen[-20:]) for account, seen in fees.items()}
    return History(descriptions, accounts, usual)


# The report


def conditions(sample: Score) -> dict[str, bool]:
    decoy = "5,799.00"
    return {
        "Every sample that has its own charge is matched to it": (
            sample.right == sample.should and not sample.wrong
        ),
        "The smaller Modelyard charge is not used": not any(
            decoy in miss["proposed"] for miss in sample.wrong
        ),
    }


def show(score: Score) -> None:
    print(f"\n{score.name}\n{'-' * len(score.name)}")
    print(f"  Proposed {score.proposed}, right {score.right}, of {score.should} that have a charge")
    print(f"  Precision {score.precision:.1f}%   Recall {score.recall:.1f}%", end="")
    print(f"   Precision when confident {score.confident_precision:.1f}% of {score.confident}")
    print("  Wrong matches:", "none" if not score.wrong else "")
    for miss in score.wrong:
        print(f"    {miss['receipt']}\n      proposed {miss['proposed']}")
        print(f"      right is {miss['right']}; {miss['why']}, confident: {miss['confident']}")
    print("  Missed matches:", "none" if not score.missed else "")
    reasons = Counter(miss["why"].split(", posted")[0] for miss in score.missed)
    for why, times in reasons.most_common():
        print(f"    {times:3}  {why}")


def summary(score: Score) -> dict[str, Any]:
    return {
        "should": score.should,
        "proposed": score.proposed,
        "right": score.right,
        "precision_percent": round(score.precision, 1),
        "recall_percent": round(score.recall, 1),
        "confident": score.confident,
        "confident_right": score.confident_right,
        "wrong": score.wrong,
        "missed": score.missed,
    }


def run(results: Path) -> bool:
    """Print both scores, save every wrong and missed match, and say whether it passed."""
    sample, more, fresh, third = samples(), made_up(), made_up(NEW_SEED), made_up(THIRD_SEED)
    print("\nMatching receipts to bank charges. No model is used.")
    for score in (sample, more, fresh, third):
        show(score)
    passed = conditions(sample)
    print()
    for name, ok in passed.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    file = results / "matching.json"
    content = {score.name: summary(score) for score in (sample, more, fresh, third)}
    file.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n")
    print(f"\nSaved to apps/api/evals/{file.name}")
    return all(passed.values())
