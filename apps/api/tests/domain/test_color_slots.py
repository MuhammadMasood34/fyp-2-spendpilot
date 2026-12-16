from hypothesis import given
from hypothesis import strategies as st

from app.domain.color_slots import SLOTS, free_slot


def test_first_three_projects_take_the_three_colors_in_order() -> None:
    assert free_slot([]) == 1
    assert free_slot([1]) == 2
    assert free_slot([1, 2]) == 3


def test_a_fourth_project_gets_no_color() -> None:
    assert free_slot([3, 1, 2]) is None


def test_a_released_color_is_used_again() -> None:
    assert free_slot([1, 3]) == 2


@given(st.lists(st.sampled_from(SLOTS)))
def test_it_never_hands_out_a_color_in_use(used: list[int]) -> None:
    slot = free_slot(used)
    assert slot not in used
    assert slot is None or slot in SLOTS
