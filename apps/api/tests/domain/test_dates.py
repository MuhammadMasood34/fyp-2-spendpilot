from datetime import date

import pytest

from app.domain.dates import in_future, parse_iso, possible_dates, too_old

TODAY = date(2026, 12, 17)
D = date(2026, 12, 9)


@pytest.mark.parametrize(
    "text",
    ["Date 2026-12-09", "2026/12/9", "9 Dec 2026", "09-Dec-26", "December 9, 2026", 
     "9th December, 2026",      "Date 2026\N{NON-BREAKING HYPHEN}12\N{NON-BREAKING HYPHEN}09"],
)  # fmt: skip
def test_one_meaning(text: str) -> None:
    assert possible_dates(text) == {D}


def test_day_and_month_can_be_unclear() -> None:
    assert possible_dates("09/12/2026") == {D, date(2026, 9, 12)}
    assert possible_dates("25/12/2026") == {date(2026, 12, 25)}


@pytest.mark.parametrize("text", ["", "Table 14", "2026-13-45", "Total 23,650"])
def test_no_date(text: str) -> None:
    assert possible_dates(text) == set()


@pytest.mark.parametrize("text", ["2026-02-30", "2026-1-5", "yesterday", "20261209", ""])
def test_only_real_iso_dates_are_accepted(text: str) -> None:
    assert parse_iso(text) is None
    assert parse_iso("2026-12-09") == D


def test_the_edges_of_what_is_believable() -> None:
    assert not in_future(date(2026, 12, 18), TODAY)  # Tomorrow, where the vendor is.
    assert in_future(date(2026, 12, 19), TODAY)
    assert not too_old(date(2025, 12, 17), TODAY)
    assert too_old(date(2025, 12, 1), TODAY)
