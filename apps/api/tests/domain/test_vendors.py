from uuid import UUID

import pytest

from app.domain.vendors import KnownVendor, clean_name, find_vendor, similar_vendor, tidy_name

MODELYARD = KnownVendor(UUID(int=1), "Modelyard AI")
PRINT = KnownVendor(UUID(int=2), "Saddar Print Works", ("SPW",))
KNOWN = [MODELYARD, PRINT]


@pytest.mark.parametrize(
    ("one", "two"),
    [
        ("Modelyard AI", "MODELYARD AI, Inc."),
        ("Saddar Print Works", "saddar  print-works (Pvt) Ltd."),
        ("Pixelbench", "PIXELBENCH*SUBSCRIPTION"),
        ("Joe's Café", "JOES CAFÉ"),
        ("Bolt & Sons", "Bolt and Sons"),
        ("Blue Cup", "SQ *BLUE CUP"),
    ],
)
def test_spellings_that_are_one_vendor(one: str, two: str) -> None:
    assert clean_name(one) == clean_name(two) != ""


@pytest.mark.parametrize(
    ("one", "two"),
    [("Clifton Grill House", "Clifton Books"), ("Uber", "Uber Eats"), ("Company", "Limited")],
)
def test_names_that_must_not_join_by_themselves(one: str, two: str) -> None:
    assert clean_name(one) != clean_name(two)


def test_a_spelling_joins_only_once_it_is_known() -> None:
    bank = "MODELYARD* API USAGE"
    assert find_vendor(bank, KNOWN) is None
    assert similar_vendor(bank, KNOWN) == MODELYARD
    taught = KnownVendor(MODELYARD.id, MODELYARD.name, ("MODELYARD* API USAGE",))
    assert find_vendor(bank, [taught, PRINT]) == taught


def test_a_taught_spelling_beats_a_vendors_own_name() -> None:
    old = KnownVendor(UUID(int=3), "Modelyrd")
    taught = KnownVendor(MODELYARD.id, MODELYARD.name, ("Modelyrd",))
    assert find_vendor("MODELYRD", [old, taught]) == taught


@pytest.mark.parametrize("name", ["Clifton Books", "", "***", "API"])
def test_nothing_similar(name: str) -> None:
    assert find_vendor(name, KNOWN) is None
    assert similar_vendor(name, KNOWN) is None


def test_a_misread_letter_is_similar_not_equal() -> None:
    assert find_vendor("Modelyard Al", KNOWN) is None
    assert similar_vendor("Modelyard Al", KNOWN) == MODELYARD


def test_names_are_tidied_for_show() -> None:
    assert tidy_name("  Clifton\n Grill   House - ") == "Clifton Grill House"
    assert len(tidy_name("x" * 500)) == 120
