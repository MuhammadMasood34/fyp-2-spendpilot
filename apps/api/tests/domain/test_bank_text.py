"""Bank text without what changes from one charge to the next, so a confirmed one teaches more."""

import pytest

from app.domain.bank_text import cleaned


@pytest.mark.parametrize(
    ("text", "left"),
    [
        # Reference numbers go.
        ("PDL4662 HOLDINGS", "holdings"),
        ("PDL4663 HOLDINGS", "holdings"),
        ("NWT SERVICES 4471", "nwt services"),
        ("NWT SERVICES REF 99-1203", "nwt services"),
        # Generic words go.
        ("POS CLIFTON GRILL", "clifton grill"),
        ("CARD PURCHASE CLIFTON GRILL", "clifton grill"),
        ("ONLINE PAYMENT NORTHWIND", "northwind"),
        ("IBFT TRANSFER NORTHWIND", "northwind"),
        # City names go, and two-letter country codes.
        ("ZIPWAY RIDES KARACHI", "zipway rides"),
        ("ZIPWAY RIDES LAHORE PK", "zipway rides"),
        ("CLOUDHARBOR SG", "cloudharbor"),
        ("NORTHWIND NEW YORK US", "northwind"),
        # What came before already: case, punctuation, and the processor before a star.
        ("Clifton-Grill, KHI.", "clifton grill"),
        ("SQ *NORTHWIND 2231", "northwind"),
    ],
)
def test_what_changes_from_charge_to_charge_is_left_out(text: str, left: str) -> None:
    assert cleaned(text) == left


@pytest.mark.parametrize(
    "text",
    [
        "ATM WITHDRAWAL 20000",
        "POS 1234 KHI",
        "CARD PAYMENT ABC",  # three letters do not say which vendor it is
        "IBFT 99812 PK",
        "",
    ],
)
def test_fewer_than_four_identifying_letters_mean_nothing(text: str) -> None:
    assert cleaned(text) is None
