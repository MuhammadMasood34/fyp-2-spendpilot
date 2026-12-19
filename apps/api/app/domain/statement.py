"""Reads a bank's CSV file into charges.

Every bank writes these differently. What can be worked out from the file is; what could mean two
things is asked. A row that cannot be read is listed with the reason and never stops the others.

Money out is positive and money back is negative, the same as receipts and credit notes.
"""

import csv
import hashlib
import io
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum

from app.domain.amounts import parse_amount
from app.domain.cards import mask_card_numbers

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 60
# How far down the header may be. Banks print the account, period and balance above it.
HEADER_WITHIN = 40


class UnreadableStatement(Exception):
    """The whole file cannot be used. The message is for the person who chose it."""


class DateOrder(StrEnum):
    DAY_FIRST = "day_first"
    MONTH_FIRST = "month_first"


class MoneyOut(StrEnum):
    """In a single amount column: which sign means money left the account."""

    MINUS = "minus"
    PLUS = "plus"


class Problem(StrEnum):
    """Why a row cannot be read. The web app turns each one into a sentence."""

    NO_DATE = "no_date"
    UNCLEAR_DATE = "unclear_date"
    FUTURE_DATE = "future_date"
    NO_DESCRIPTION = "no_description"
    NO_AMOUNT = "no_amount"
    UNCLEAR_AMOUNT = "unclear_amount"
    TWO_AMOUNTS = "two_amounts"


class Question(StrEnum):
    """What a person has to settle before anything can be imported."""

    COLUMNS = "columns"
    DATE_ORDER = "date_order"
    MONEY_OUT = "money_out"


@dataclass(frozen=True)
class Mapping:
    """Which column is which. Either debit and credit are set, or amount is."""

    header_row: int
    date: int | None = None
    description: int | None = None
    debit: int | None = None
    credit: int | None = None
    amount: int | None = None
    money_out: MoneyOut | None = None
    date_order: DateOrder | None = None
    # Beside one amount column, a column that says DR or CR on each row. DR is money out.
    sign: int | None = None

    @property
    def has_columns(self) -> bool:
        money = self.amount is not None or self.debit is not None or self.credit is not None
        return self.date is not None and self.description is not None and money


@dataclass(frozen=True)
class StatementRow:
    line: int
    posted_on: date
    description: str
    amount_minor: int
    fingerprint: str = ""


@dataclass(frozen=True)
class BadRow:
    line: int
    problem: Problem
    text: str


@dataclass(frozen=True)
class DateChoice:
    """A date in the file that could be read two ways."""

    text: str
    day_first: date
    month_first: date


@dataclass(frozen=True)
class ReadStatement:
    mapping: Mapping
    questions: tuple[Question, ...]
    rows: tuple[StatementRow, ...] = ()
    bad: tuple[BadRow, ...] = ()
    date_choice: DateChoice | None = None
    dates_disagree: bool = False


# Opening the file


def table_of(content: bytes) -> list[list[str]]:
    """The file as rows of cells, whatever it is encoded in and separated by."""
    if len(content) > MAX_BYTES:
        raise UnreadableStatement("This file is larger than 5 MB. Export a shorter period.")
    text = _decode(content)
    if not text.strip():
        raise UnreadableStatement("This file is empty. Export the statement again.")
    try:
        rows = max(
            (list(csv.reader(io.StringIO(text), delimiter=mark)) for mark in ",;\t|"),
            key=_evenness,
        )
    except csv.Error:
        raise UnreadableStatement("This file is damaged. Export the statement again.") from None
    if len(rows) > MAX_ROWS:
        raise UnreadableStatement(
            f"This file has more than {MAX_ROWS:,} rows. Export a shorter period."
        )
    if _evenness(rows) == (0, 0) or max(map(len, rows)) > MAX_COLUMNS:
        raise UnreadableStatement(
            "This doesn't look like a CSV statement. Download it from your bank as CSV, not as "
            "PDF or Excel."
        )
    return [[" ".join(cell.split()) for cell in row] for row in rows]


def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\x00" in content[:2000]:
        raise UnreadableStatement(
            "This isn't a CSV file. Download the statement from your bank as CSV."
        )
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnreadableStatement("This file's text can't be read. Save it as UTF-8 CSV.")


def _evenness(rows: list[list[str]]) -> tuple[int, int]:
    """How many rows share the most common width, if that is more than one column."""
    widths = Counter(len(row) for row in rows if len(row) > 1)
    if not widths:
        return 0, 0
    width, count = max(widths.items(), key=lambda item: (item[1], item[0]))
    return count, width


# Finding the columns

_WORDS = {
    "date": ("transaction date", "txn date", "trans date", "posting date", "posted", "date"),
    "description": (
        "description", "narration", "particulars", "details", "merchant", "transaction details",
        "remarks", "payee", "memo",
    ),
    "debit": ("debit", "withdrawal", "withdrawals", "paid out", "money out", "dr"),
    "credit": ("credit", "deposit", "deposits", "paid in", "money in", "cr"),
    "amount": ("amount", "transaction amount", "value"),
}  # fmt: skip


def _words(cell: str) -> str:
    return " ".join(re.findall(r"[a-z]+", unicodedata.normalize("NFKC", cell).casefold()))


def _column(header: Sequence[str], kind: str) -> int | None:
    """The column whose title fits best. An exact title wins over one that only contains it."""
    titles = [_words(cell) for cell in header]
    for word in _WORDS[kind]:
        if word in titles:
            return titles.index(word)
    for word in _WORDS[kind]:
        for place, title in enumerate(titles):
            if f" {word} " in f" {title} " and "balance" not in title:
                return place
    return None


def columns_of(header_row: int, header: Sequence[str]) -> Mapping:
    debit, credit = _column(header, "debit"), _column(header, "credit")
    both = debit is not None and credit is not None and debit != credit
    return Mapping(
        header_row=header_row,
        date=_column(header, "date"),
        description=_column(header, "description"),
        debit=debit if both else None,
        credit=credit if both else None,
        amount=None if both else _column(header, "amount"),
    )


def suggest(
    table: Sequence[Sequence[str]], remembered: tuple[Mapping, Sequence[str]] | None = None
) -> Mapping:
    """Find the header and its columns. A header seen before brings its answers with it."""
    top = list(table[:HEADER_WITHIN])
    if remembered:
        mapping, titles = remembered
        for place, row in enumerate(top):
            if titles and [_words(cell) for cell in row] == [_words(cell) for cell in titles]:
                return replace(mapping, header_row=place)
    for place, row in enumerate(top):
        mapping = columns_of(place, row)
        if mapping.has_columns:
            return mapping
    # No titles we know. The widest of the first rows is the best place to start asking.
    widest = max(range(len(top)), key=lambda place: (sum(map(bool, top[place])), -place))
    return columns_of(widest, top[widest])


# Reading the rows


def read_statement(table: Sequence[Sequence[str]], mapping: Mapping, today: date) -> ReadStatement:
    body = [
        (line, row)
        for line, row in enumerate(table[mapping.header_row + 1 :], start=mapping.header_row + 2)
        if any(row)
    ]
    if not mapping.has_columns:
        return ReadStatement(mapping, (Question.COLUMNS,))
    cells = [_cell(row, mapping.date) for _, row in body]
    order, choice, disagree = settle_order(cells, mapping.date_order)
    mapping = replace(mapping, date_order=order)
    if mapping.amount is not None and mapping.sign is None:
        mapping = replace(mapping, sign=_sign_column(body, mapping))
    if mapping.amount is not None and mapping.sign is None:
        mapping = replace(mapping, money_out=_money_out(body, mapping))

    questions = []
    if choice is not None and order is None:
        questions.append(Question.DATE_ORDER)
    if mapping.amount is not None and mapping.sign is None and mapping.money_out is None:
        questions.append(Question.MONEY_OUT)
    if questions:
        return ReadStatement(mapping, tuple(questions), date_choice=choice)

    debits = [parse_amount(_cell(row, mapping.debit)) or 0 for _, row in body]
    # Some banks write money out as a minus in its own column. It is still money out.
    minus_debits = any(debits) and all(amount <= 0 for amount in debits)
    rows: list[StatementRow] = []
    bad: list[BadRow] = []
    seen: Counter[tuple[date, str, int]] = Counter()
    for line, row in body:
        result = _read_row(line, row, mapping, today, minus_debits=minus_debits)
        if isinstance(result, Problem):
            text = ", ".join(cell for cell in row if cell)
            bad.append(BadRow(line, result, mask_card_numbers(text)[:200]))
            continue
        key = (result.posted_on, result.description.casefold(), result.amount_minor)
        seen[key] += 1
        rows.append(replace(result, fingerprint=_fingerprint(*key, seen[key])))
    return ReadStatement(mapping, (), tuple(rows), tuple(bad), choice, disagree)


def _cell(row: Sequence[str], place: int | None) -> str:
    return row[place].strip() if place is not None and place < len(row) else ""


def _read_row(
    line: int, row: Sequence[str], mapping: Mapping, today: date, *, minus_debits: bool
) -> StatementRow | Problem:
    when = _cell(row, mapping.date)
    if not when:
        return Problem.NO_DATE
    meanings = readings(when)
    posted_on = meanings[0] if mapping.date_order is not DateOrder.MONTH_FIRST else meanings[1]
    if posted_on is None:
        return Problem.UNCLEAR_DATE if any(c.isdigit() for c in when) else Problem.NO_DATE
    if posted_on > today:
        return Problem.FUTURE_DATE
    amount = _amount(row, mapping, minus_debits=minus_debits)
    if isinstance(amount, Problem):
        return amount
    description = mask_card_numbers(_cell(row, mapping.description))[:300]
    if not description:
        return Problem.NO_DESCRIPTION
    return StatementRow(line, posted_on, description, amount)


def _amount(row: Sequence[str], mapping: Mapping, *, minus_debits: bool) -> int | Problem:
    if mapping.amount is not None:
        text = _cell(row, mapping.amount)
        amount = _read_amount(text)
        if isinstance(amount, Problem):
            return amount
        if amount == 0:
            return Problem.NO_AMOUNT
        if mapping.sign is not None:
            side = _SIDES.get(_cell(row, mapping.sign).casefold())
            if side is None:
                return Problem.UNCLEAR_AMOUNT
            return abs(amount) * side
        return amount if mapping.money_out is MoneyOut.PLUS else -amount
    out = _read_amount(_cell(row, mapping.debit))
    back = _read_amount(_cell(row, mapping.credit))
    if isinstance(out, Problem):
        return out
    if isinstance(back, Problem):
        return back
    if out and back:
        return Problem.TWO_AMOUNTS
    if not out and not back:
        return Problem.NO_AMOUNT
    if out:
        return -out if minus_debits else out
    return -abs(back)


# "12,50" is 12.50 in some countries and a slip in others. On a receipt the total settles it. Here
# nothing does, so nobody guesses.
_COMMA_AS_POINT = re.compile(r",\d{1,2}(?![\d,])")


def _read_amount(text: str) -> int | Problem:
    """Empty, a dash and 0.00 all mean there is nothing in this column."""
    if text in ("", "-", "--"):
        return 0
    if _COMMA_AS_POINT.search(text):
        return Problem.UNCLEAR_AMOUNT
    amount = parse_amount(text)
    return Problem.UNCLEAR_AMOUNT if amount is None else amount


_OWN_SIGN = re.compile(r"\b(dr|cr)\b", re.IGNORECASE)
# What a DR/CR column can say, and which way the money went: out is plus on a charge.
_SIDES = {"dr": 1, "d": 1, "debit": 1, "cr": -1, "c": -1, "credit": -1}


def _sign_column(body: Sequence[tuple[int, Sequence[str]]], mapping: Mapping) -> int | None:
    """The column, other than the ones already chosen, where every filled cell says DR or CR."""
    taken = {mapping.date, mapping.description, mapping.amount}
    width = max((len(row) for _, row in body), default=0)
    for place in range(width):
        if place in taken:
            continue
        cells = [_cell(row, place).casefold() for _, row in body]
        filled = [cell for cell in cells if cell]
        if filled and all(cell in _SIDES for cell in filled) and len(filled) * 2 >= len(cells):
            return place
    return None


def _money_out(body: Sequence[tuple[int, Sequence[str]]], mapping: Mapping) -> MoneyOut | None:
    """ "500 Dr" and "500 Cr" say it themselves. Otherwise a person does."""
    if any(_OWN_SIGN.search(_cell(row, mapping.amount)) for _, row in body):
        return MoneyOut.PLUS
    return mapping.money_out


def _fingerprint(posted_on: date, description: str, amount_minor: int, occurrence: int) -> str:
    """The occurrence keeps two identical real charges on one day apart."""
    parts = f"{posted_on.isoformat()}|{description}|{amount_minor}|{occurrence}"
    return hashlib.sha256(parts.encode()).hexdigest()


# Dates

_YEAR_FIRST = re.compile(r"^(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})$")
_YEAR_LAST = re.compile(r"^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_NAMED_DAY = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[-/. ]*([a-z]{3,9})[-/., ]*(\d{4}|\d{2})$")
_NAMED_MONTH = re.compile(r"^([a-z]{3,9})[-/. ]*(\d{1,2})(?:st|nd|rd|th)?[-/., ]+(\d{4}|\d{2})$")
_TIME = re.compile(r"[ t]+\d{1,2}:\d{2}(:\d{2})?(\.\d+)?( ?[ap]m)?z?$")


def readings(text: str) -> tuple[date | None, date | None]:
    """What a date means with the day first, and with the month first."""
    text = _TIME.sub("", unicodedata.normalize("NFKC", text).casefold().strip())
    if found := _YEAR_FIRST.match(text):
        one = _real(found[1], found[2], found[3])
        return one, one
    if found := _YEAR_LAST.match(text):
        return _real(found[3], found[2], found[1]), _real(found[3], found[1], found[2])
    if found := _NAMED_DAY.match(text):
        day, month, year = found[1], found[2], found[3]
    elif found := _NAMED_MONTH.match(text):
        month, day, year = found[1], found[2], found[3]
    else:
        return None, None
    if month[:3] not in _MONTHS:
        return None, None
    one = _real(year, str(_MONTHS.index(month[:3]) + 1), day)
    return one, one


def _real(year: str, month: str, day: str) -> date | None:
    try:
        return date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
    except ValueError:
        return None


def settle_order(
    cells: Sequence[str], chosen: DateOrder | None
) -> tuple[DateOrder | None, DateChoice | None, bool]:
    """Which way round the dates are: from the file if it says, otherwise from a person.

    A date such as 13/12/2026 has only one meaning, and settles its whole column. Returns the
    order, a date that could be read two ways, and whether the dates contradict each other.
    """
    day_first = month_first = 0
    choice = None
    for cell in cells:
        one, two = readings(cell)
        if one and two and one != two:
            choice = choice or DateChoice(cell, one, two)
        elif one and not two:
            day_first += 1
        elif two and not one:
            month_first += 1
    if day_first and month_first:
        # Follow a person if they said, otherwise the larger group. The others are listed as bad.
        larger = DateOrder.DAY_FIRST if day_first >= month_first else DateOrder.MONTH_FIRST
        return chosen or (None if choice else larger), choice, True
    if day_first or month_first:
        return (DateOrder.DAY_FIRST if day_first else DateOrder.MONTH_FIRST), choice, False
    if choice is None:
        return chosen or DateOrder.DAY_FIRST, None, False
    return chosen, choice, False
