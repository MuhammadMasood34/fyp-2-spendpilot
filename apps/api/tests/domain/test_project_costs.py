"""Receipt lines that name projects, the forecast, and client statements."""

from datetime import date
from uuid import UUID, uuid5

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.forecast import (
    Cost,
    forecast,
    subscriptions,
)
from app.domain.project_lines import lines_by_project
from app.domain.statements import csv_text, markup_of, plain_amount

SPACE = UUID(int=3)
HARBOR, FLEET, SOUK, INTERNAL = (uuid5(SPACE, name) for name in ("h", "f", "s", "i"))
PROJECTS = [
    (HARBOR, "Harbor Clinics"),
    (FLEET, "Fleetline"),
    (SOUK, "Souk Market"),
    (INTERNAL, "Internal"),
]


# Lines that name a project


def test_tags_and_keys_name_projects_and_the_rest_goes_to_internal() -> None:
    """The Cloudharbor invoice: 40, 30, 20 and 10 percent."""
    lines = [
        ("Compute, tag project=harbor", 25_537),
        ("Database, tag project=fleetline", 19_153),
        ("Storage, tag project=souk", 12_768),
        ("Support plan, untagged", 6_384),
    ]
    assert lines_by_project(lines, PROJECTS, internal=INTERNAL) == [
        (HARBOR, 25_537),
        (FLEET, 19_153),
        (SOUK, 12_768),
        (INTERNAL, 6_384),
    ]


def test_api_keys_name_projects() -> None:
    lines = [
        ("API usage, key harbor-prod", 16_412),
        ("API usage, key souk-prod", 8_952),
        ("API usage, key internal-dev", 4_476),
    ]
    assert lines_by_project(lines, PROJECTS, internal=INTERNAL) == [
        (HARBOR, 16_412),
        (SOUK, 8_952),
        (INTERNAL, 4_476),
    ]


def test_two_lines_for_one_project_add_up() -> None:
    lines = [("harbor-prod", 100), ("harbor-staging", 50), ("souk-prod", 50)]
    assert lines_by_project(lines, PROJECTS, internal=None) == [(HARBOR, 150), (SOUK, 50)]


@pytest.mark.parametrize(
    ("lines", "internal"),
    [
        ([("BBQ platter x4", 1_280_000), ("Karahi x2", 590_000)], INTERNAL),  # names nothing
        ([("Compute, project=harbor", 100), ("Support, untagged", 10)], None),  # nowhere to go
        ([("harbor and souk together", 100)], INTERNAL),  # names two
        ([("Compute, project=harbor", None)], INTERNAL),  # no amount
        ([], INTERNAL),
    ],
)
def test_when_the_lines_do_not_say_nothing_is_guessed(
    lines: list[tuple[str, int | None]], internal: UUID | None
) -> None:
    assert lines_by_project(lines, PROJECTS, internal=internal) is None


def test_a_word_two_projects_share_names_neither() -> None:
    both = [*PROJECTS, (uuid5(SPACE, "x"), "Harbor Ferries")]
    assert lines_by_project([("project=harbor", 10)], both, internal=None) is None
    assert lines_by_project([("project=harbor-ferries", 10)], both, internal=None) is not None


def test_short_or_common_words_name_nothing() -> None:
    projects = [(HARBOR, "AI Lab"), (FLEET, "The App")]
    assert lines_by_project([("AI usage", 10)], projects, internal=None) is None
    assert lines_by_project([("key ailab-prod", 10)], projects, internal=None) == [(HARBOR, 10)]


# Subscriptions and the forecast

ZOOM, CLOUD, LUNCH = (uuid5(SPACE, name) for name in ("zoom", "cloud", "lunch"))
DECEMBER = date(2026, 12, 1)


def test_a_subscription_is_charged_once_in_each_of_the_last_two_months() -> None:
    history = [
        (ZOOM, date(2026, 10, 7), 5_700),
        (ZOOM, date(2026, 11, 7), 6_500),  # within 30%
        (CLOUD, date(2026, 10, 3), 10_000),
        (CLOUD, date(2026, 11, 3), 14_000),  # 40% more
        (LUNCH, date(2026, 11, 3), 2_000),
        (LUNCH, date(2026, 11, 20), 2_000),  # twice in one month
    ]
    assert subscriptions(history, DECEMBER, marked=set()) == {ZOOM}
    assert subscriptions(history, DECEMBER, marked={CLOUD}) == {ZOOM, CLOUD}
    assert subscriptions(history[:1], DECEMBER, marked=set()) == set()


def test_the_forecast_counts_a_subscription_once_and_projects_the_rest() -> None:
    costs = [
        Cost(ZOOM, date(2026, 12, 7), 6_500),
        Cost(LUNCH, date(2026, 12, 3), 3_000),
        Cost(None, date(2026, 12, 9), 7_000),
    ]
    result = forecast(
        costs,
        month=DECEMBER,
        today=date(2026, 12, 10),
        subscriptions={ZOOM, CLOUD},
        expected={CLOUD: 12_000},
    )
    assert result is not None
    assert [(item.vendor_id, item.amount_minor, item.charged) for item in result.subscriptions] == [
        (ZOOM, 6_500, True),
        (CLOUD, 12_000, False),
    ]
    assert result.rest_so_far_minor == 10_000
    assert result.days_passed == 10
    assert result.days_left == 21
    # 10,000 over 10 days is 1,000 a day, for 21 more days.
    assert result.rest_later_minor == 21_000
    assert result.total_minor == 6_500 + 12_000 + 10_000 + 21_000


def test_no_forecast_in_the_first_five_days() -> None:
    costs = [Cost(LUNCH, date(2026, 12, 3), 3_000)]
    assert forecast(costs, DECEMBER, date(2026, 12, 5), set(), {}) is None
    assert forecast(costs, DECEMBER, date(2026, 12, 6), set(), {}) is not None


def test_a_finished_month_is_what_was_spent() -> None:
    costs = [Cost(LUNCH, date(2026, 11, 3), 3_000)]
    result = forecast(costs, date(2026, 11, 1), date(2026, 12, 18), {ZOOM}, {ZOOM: 900})
    assert result is not None
    assert result.days_left == 0
    assert result.total_minor == 3_000 + 900


@given(st.lists(st.integers(min_value=-(10**9), max_value=10**9), max_size=20), st.integers(6, 31))
def test_the_forecast_is_whole_minor_units(amounts: list[int], day: int) -> None:
    costs = [Cost(None, date(2026, 12, 1), amount) for amount in amounts]
    result = forecast(costs, DECEMBER, date(2026, 12, day), set(), {})
    assert result is not None
    assert type(result.total_minor) is int
    assert result.rest_so_far_minor == sum(amounts)


# Client statements


@pytest.mark.parametrize(
    ("costs", "bp", "markup"),
    [
        (10_000, 1_000, 1_000),
        (12_345, 1_500, 1_852),
        (5, 1_000, 1),
        (-12_345, 1_500, -1_852),
        (0, 500, 0),
    ],
)
def test_markup_rounds_half_away_from_zero(costs: int, bp: int, markup: int) -> None:
    assert markup_of(costs, bp) == markup


def test_csv_cells_that_could_run_a_formula_are_neutralized() -> None:
    text = csv_text(
        [
            ["Item", "Amount"],
            ['=HYPERLINK("http://x")', "12.50"],
            ["+1 shop", "-3.00"],
            ["@SUM(A1)", "1"],
            ['Quote " inside', "2"],
        ]
    )
    assert text.splitlines() == [
        '"Item","Amount"',
        '"\'=HYPERLINK(""http://x"")","12.50"',
        '"\'+1 shop","\'-3.00"',
        '"\'@SUM(A1)","1"',
        '"Quote "" inside","2"',
    ]


def test_a_csv_amount_is_written_from_minor_units_without_a_float() -> None:
    assert plain_amount(123_456) == "1234.56"
    assert plain_amount(5) == "0.05"
    assert plain_amount(-1_050) == "-10.50"
    assert plain_amount(10**15) == "10000000000000.00"
