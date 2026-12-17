import ast
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.domain.money import MAX_MINOR, Currency, Money, SignedMoney, show_money

DOMAIN = Path(__file__).parents[2] / "app" / "domain"


@given(st.integers(min_value=0, max_value=MAX_MINOR), st.sampled_from(Currency))
def test_money_survives_json_exactly(amount: int, currency: Currency) -> None:
    money = Money(amount_minor=amount, currency=currency)
    again = Money.model_validate_json(money.model_dump_json())
    assert again == money
    assert type(again.amount_minor) is int


@pytest.mark.parametrize("amount", ["12.5", "10.0", '"100"', "true", "null", "-1"])
def test_money_refuses_anything_but_a_whole_number(amount: str) -> None:
    with pytest.raises(ValidationError):
        Money.model_validate_json(f'{{"amount_minor": {amount}, "currency": "USD"}}')


def test_money_stays_inside_what_javascript_can_hold() -> None:
    assert MAX_MINOR < 2**53
    with pytest.raises(ValidationError):
        Money(amount_minor=MAX_MINOR + 1, currency=Currency.USD)


def test_money_refuses_an_unknown_currency() -> None:
    with pytest.raises(ValidationError):
        Money.model_validate({"amount_minor": 1, "currency": "XXX"})


def test_a_refund_is_negative_but_a_budget_never_is() -> None:
    refund = {"amount_minor": -2500, "currency": "USD"}
    assert SignedMoney.model_validate(refund).amount_minor == -2500
    with pytest.raises(ValidationError):
        Money.model_validate(refund)
    for amount in ("-25.5", "1.0", '"-25"'):
        with pytest.raises(ValidationError):
            SignedMoney.model_validate_json(f'{{"amount_minor": {amount}, "currency": "USD"}}')


@pytest.mark.parametrize(
    ("amount", "currency", "text"),
    [
        (2365000, Currency.PKR, "Rs 23,650"),
        (2365050, Currency.PKR, "Rs 23,650.50"),
        (63842, Currency.USD, "$638.42"),
        (-2500, Currency.USD, "-$25.00"),
        (5, Currency.AED, "AED 0.05"),
    ],
)
def test_amounts_are_written_like_the_web_app(amount: int, currency: Currency, text: str) -> None:
    assert show_money(amount, currency) == text


def test_domain_does_not_import_database_or_network_code() -> None:
    banned = {"sqlalchemy", "psycopg", "fastapi", "httpx", "procrastinate", "socket", "urllib"}
    banned |= {"openai", "PIL", "pypdfium2"}
    for path in DOMAIN.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            assert not {name.split(".")[0] for name in names} & banned, path.name
