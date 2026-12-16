"""Only three project colors exist. Later projects use gray plus their name."""

from collections.abc import Iterable

SLOTS = (1, 2, 3)


def free_slot(used: Iterable[int]) -> int | None:
    taken = set(used)
    return next((slot for slot in SLOTS if slot not in taken), None)
