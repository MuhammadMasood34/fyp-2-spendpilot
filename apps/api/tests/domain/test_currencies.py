import pytest

from app.domain.currencies import Settled, settle_currency
from app.domain.money import Currency

PKR, USD, INR, CAD = Currency.PKR, Currency.USD, Currency.INR, Currency.CAD


@pytest.mark.parametrize(
    ("said", "evidence", "used", "base", "expected"),
    [
        ("USD", "Total USD", (), PKR, Settled(USD, True)),
        ("PKR", "Total PKR", (), USD, Settled(PKR, True)),
        ("€", "€12.00", (), USD, Settled(Currency.EUR, True)),
        # A bare symbol: this vendor's past decides, then the organization's own currency.
        ("$", "$19.00", (CAD,), USD, Settled(CAD, True)),
        ("$", "$19.00", (), USD, Settled(USD, True)),
        ("Rs", "Rs 500", (), PKR, Settled(PKR, True)),
        ("Rs", "Rs 500", (), INR, Settled(INR, True)),
        # Nothing settles it, so a person must.
        ("$", "$19.00", (), PKR, Settled(USD, False)),
        ("INR", "Rs 500", (), USD, Settled(INR, False)),
        (None, "", (), PKR, Settled(PKR, False)),
        ("USD", "", (), USD, Settled(USD, False)),
        # The model says one thing and the paper another. The paper wins, and a person checks.
        ("USD", "Total PKR", (), USD, Settled(PKR, False)),
    ],
)
def test_settling(
    said: str | None, evidence: str, used: tuple[Currency, ...], base: Currency, expected: Settled
) -> None:
    assert settle_currency(said, evidence, vendor_used=used, base=base) == expected
