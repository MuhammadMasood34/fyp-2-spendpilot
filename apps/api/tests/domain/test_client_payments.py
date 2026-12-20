from datetime import date
from uuid import uuid4

from app.domain.client_payments import Covered, MoneyIn, Proof, compare, reference_key

DEC = Covered("PKR", date(2026, 11, 1), date(2026, 12, 31))


def proof(amount: int = 45_000_000, on: date = date(2026, 12, 10), **kw: object) -> Proof:
    values: dict[str, object] = {
        "id": uuid4(),
        "amount_minor": amount,
        "currency": "PKR",
        "paid_on": on,
        "reference": "TX884120",
        "sender": "Harbor Health",
    }
    values.update(kw)
    return Proof(**values)  # type: ignore[arg-type]


def row(amount: int = 45_000_000, on: date = date(2026, 12, 11), text: str = "IBFT IN") -> MoneyIn:
    return MoneyIn(uuid4(), on, amount, "PKR", text)


def test_one_exact_row_means_the_money_arrived() -> None:
    bank = row(text="IBFT IN HARBOR HEALTH")
    result = compare(proof(), [bank, row(amount=44_999_900)], [DEC])
    assert result.state == "arrived"
    assert result.row == bank


def test_three_days_is_the_limit() -> None:
    assert compare(proof(), [row(on=date(2026, 12, 13))], [DEC]).state == "arrived"
    assert compare(proof(), [row(on=date(2026, 12, 14))], [DEC]).state == "not_in_bank"


def test_a_changed_amount_is_not_in_the_bank() -> None:
    assert compare(proof(amount=54_000_000), [row()], [DEC]).state == "not_in_bank"


def test_a_different_reference_in_the_bank_text_is_someone_else() -> None:
    other = row(text="IBFT IN REF 99120044")
    assert compare(proof(sender=None), [other], [DEC]).state == "not_in_bank"
    mine = row(text="IBFT IN REF TX884120")
    assert compare(proof(sender=None), [mine], [DEC]).state == "arrived"


def test_waiting_until_the_statement_covers_the_days() -> None:
    early = Covered("PKR", date(2026, 11, 1), date(2026, 12, 12))
    assert compare(proof(), [], [early]).state == "waiting"
    assert compare(proof(), [], [DEC]).state == "not_in_bank"


def test_two_rows_ask_a_person() -> None:
    assert compare(proof(), [row(), row(on=date(2026, 12, 9))], [DEC]).state == "choose"


def test_a_used_reference_or_row_is_already_used() -> None:
    used = compare(proof(), [row()], [DEC], used_references=frozenset({"TX884120"}))
    assert used.state == "already_used"
    assert used.used == "reference"
    bank = row()
    taken = compare(proof(), [bank], [DEC], used_rows=frozenset({bank.charge_id}))
    assert taken.state == "already_used"
    assert taken.used == "bank_row"


def test_another_currency_is_only_ever_offered() -> None:
    def convert(amount: int, _from: str, _to: str, _on: date) -> int:
        return amount * 280

    dollars = proof(amount=160_000, currency="USD")
    near = row(amount=160_000 * 280 + 1_000_000)  # about 2% off
    far = row(amount=160_000 * 300)
    result = compare(dollars, [near, far], [DEC], convert=convert)
    assert result.state == "choose"
    assert [c.row for c in result.choices] == [near]


def test_unread_proof_never_matches() -> None:
    assert compare(proof(amount=None), [row()], [DEC]).state == "unread"  # type: ignore[arg-type]


def test_reference_key_ignores_spacing() -> None:
    assert reference_key("tx-884 120") == "TX884120"
    assert reference_key("12") is None
