from datetime import date

from app.domain.overview import month_to_open, running_totals


def test_running_totals_add_up_day_by_day_and_stop_at_the_last_day() -> None:
    daily = {date(2026, 12, 1): 100, date(2026, 12, 3): 250, date(2026, 12, 9): 5}
    assert running_totals(daily, date(2026, 12, 1), date(2026, 12, 4)) == [100, 100, 350, 350]


def test_a_month_with_nothing_is_all_zero() -> None:
    assert running_totals({}, date(2026, 11, 1), date(2026, 11, 3)) == [0, 0, 0]


def test_refunds_bring_the_total_down() -> None:
    daily = {date(2026, 12, 1): 1000, date(2026, 12, 2): -300}
    assert running_totals(daily, date(2026, 12, 1), date(2026, 12, 2)) == [1000, 700]


def test_a_company_opens_on_the_current_month() -> None:
    today = date(2026, 12, 19)
    with_data = [date(2026, 11, 1)]
    assert month_to_open(None, today, with_data, sample=False) == date(2026, 12, 1)


def test_a_sample_company_opens_on_its_latest_month_with_data() -> None:
    today = date(2027, 3, 2)
    with_data = [date(2026, 12, 1), date(2026, 11, 1)]
    assert month_to_open(None, today, with_data, sample=True) == date(2026, 12, 1)
    assert month_to_open(None, today, [], sample=True) == date(2027, 3, 1)


def test_a_chosen_month_wins_and_is_turned_into_its_first_day() -> None:
    assert month_to_open(date(2026, 11, 17), date(2026, 12, 19), [], sample=True) == date(
        2026, 11, 1
    )
