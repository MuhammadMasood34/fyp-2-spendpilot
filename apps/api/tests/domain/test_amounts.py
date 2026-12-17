import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.amounts import amounts_in, parse_amount
from app.domain.money import MAX_MINOR


@pytest.mark.parametrize(
    ("printed", "minor"),
    [
        ("$638.42", 63842),
        ("Rs 23,650", 2365000),
        ("Rs. 23,650/-", 2365000),
        ("PKR 23,65,000.50", 236500050),
        ("1,234,567.89", 123456789),
        ("1.234,56 €", 123456),
        ("1 234,56", 123456),
        ("1\N{NO-BREAK SPACE}234.56", 123456),
        ("12,50", 1250),
        ("12.5", 1250),
        ("1,234", 123400),
        ("1.234", 123400),
        ("0.07", 7),
        (".50", 50),
        ("0", 0),
        # Floats get these two wrong.
        ("1.15", 115),
        ("8.29", 829),
        ("US$ 72", 7200),
        ("٢٣\N{ARABIC THOUSANDS SEPARATOR}٦٥٠", 2365000),
    ],
)
def test_printed_amounts_become_minor_units(printed: str, minor: int) -> None:
    assert parse_amount(printed) == minor


@pytest.mark.parametrize(
    "printed",
    [
        "-$25.00",
        "$-25.00",
        "\N{MINUS SIGN}$25.00",
        "\N{NON-BREAKING HYPHEN}$25.00",
        "($25.00)",
        "25.00-",
        "25.00 CR",
        "- 25",
    ],
)
def test_every_way_of_printing_a_minus(printed: str) -> None:
    assert parse_amount(printed) == -2500


@pytest.mark.parametrize(
    "printed",
    ["", "free", "12.345.6", "1,2,3", "1,23,4", "12.50 14.00", "1.2345", "9" * 30, "2 x 300"],
)
def test_unclear_amounts_are_refused_not_guessed(printed: str) -> None:
    assert parse_amount(printed) is None


@given(st.integers(min_value=-MAX_MINOR, max_value=MAX_MINOR))
def test_any_amount_survives_being_printed(minor: int) -> None:
    whole, cents = divmod(abs(minor), 100)
    sign = "-" if minor < 0 else ""
    assert parse_amount(f"{sign}${whole:,}.{cents:02}") == minor
    assert parse_amount(f"{sign}{whole}.{cents:02}") == minor


def test_amounts_are_found_inside_a_sentence() -> None:
    assert amounts_in("Total PKR Rs 23,650") == {2365000}
    assert amounts_in("Subtotal 10.00, tax 1.50, total 11.50") == {1000, 150, 1150}
    assert amounts_in("Total") == set()
