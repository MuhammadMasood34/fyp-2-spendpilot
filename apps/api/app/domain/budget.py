"""A project's purchase budget: how close the month's spending is. Never blocks saving."""

from typing import Literal

# "Close to budget" from this share of the budget, in basis points (80%).
CLOSE_BP = 8_000

BudgetState = Literal["fine", "close", "over"]


def budget_state(spent_minor: int, budget_minor: int | None) -> BudgetState | None:
    """None without a budget. Over only above 100%; exactly the budget is close."""
    if not budget_minor or budget_minor <= 0:
        return None
    if spent_minor > budget_minor:
        return "over"
    if spent_minor * 10_000 >= budget_minor * CLOSE_BP:
        return "close"
    return "fine"
