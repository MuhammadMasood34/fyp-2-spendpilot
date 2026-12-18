"""Client statements: the markup, and a CSV that a spreadsheet can't mistake for formulas."""

from collections.abc import Iterable, Sequence

from app.domain.splits import WHOLE

# A spreadsheet runs a cell that starts with one of these.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def markup_of(costs_minor: int, markup_bp: int) -> int:
    """The handling charge on top of the costs, rounded half away from zero, once."""
    whole, left = divmod(abs(costs_minor) * markup_bp, WHOLE)
    rounded = whole + (1 if left * 2 >= WHOLE else 0)
    return -rounded if costs_minor < 0 else rounded


def csv_cell(value: str) -> str:
    if value.startswith(_FORMULA_START):
        value = "'" + value
    return '"' + value.replace('"', '""') + '"'


def csv_text(rows: Iterable[Sequence[str]]) -> str:
    return "".join(",".join(csv_cell(cell) for cell in row) + "\r\n" for row in rows)


def plain_amount(amount_minor: int) -> str:
    """Minor units as a plain number for a spreadsheet, "-10.50". Every currency here has cents."""
    whole, cents = divmod(abs(amount_minor), 100)
    return f"{'-' if amount_minor < 0 else ''}{whole}.{cents:02}"
