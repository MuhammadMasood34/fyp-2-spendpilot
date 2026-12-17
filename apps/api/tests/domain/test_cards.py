import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.cards import mask_card_numbers


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Visa 4111 1111 1111 1111 approved", "Visa •••• 1111 approved"),
        ("4111-1111-1111-1234", "•••• 1234"),
        ("Amex 3782 822463 10005.", "Amex •••• 0005."),
        ("card 4111111111111111", "card •••• 1111"),
        ("IMG_4111111111111111.jpg", "IMG_•••• 1111.jpg"),
        ("1234 1234 1234 1234567890123456", "•••• 3456"),
        # One digit misread, so the usual checksum fails. It is still most of a card number.
        ("4111 1111 1111 1112", "•••• 1112"),
    ],
)
def test_long_card_numbers_keep_only_the_last_four(text: str, masked: str) -> None:
    assert mask_card_numbers(text) == masked


@pytest.mark.parametrize(
    "text",
    [
        "Card ending 1111",
        "**** **** **** 1111",
        "Rs 1,234,567.89",
        "2026-12-12 Invoice 20261212",
        "Phone +92 300 1234567",
        "Invoice CLOUD-DEC-2026",
    ],
)
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert mask_card_numbers(text) == text


@given(st.text(alphabet="0123456789 -a", max_size=60))
def test_no_thirteen_digits_in_a_row_survive(text: str) -> None:
    assert not re.search(r"\d{13}", mask_card_numbers(text))
