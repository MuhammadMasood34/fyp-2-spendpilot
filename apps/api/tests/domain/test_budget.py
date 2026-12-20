from app.domain.budget import budget_state


def test_close_from_80_percent_and_over_only_above_100() -> None:
    assert budget_state(7_999, 10_000) == "fine"
    assert budget_state(8_000, 10_000) == "close"
    assert budget_state(10_000, 10_000) == "close"
    assert budget_state(10_001, 10_000) == "over"


def test_no_budget_no_state() -> None:
    assert budget_state(5_000, None) is None
    assert budget_state(5_000, 0) is None
