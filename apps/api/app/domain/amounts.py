"""Amounts as printed on paper, turned into whole minor units. No floats."""

import re
import unicodedata

from app.domain.money import MAX_MINOR

# Every currency in Currency has two decimal places. The web app's table says the same.
DIGITS = 2

# After NFKC, which folds the other kinds into these.
_MINUS = "-\N{HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{MINUS SIGN}"
_SPACES = re.compile(r"\s+")
_NUMBER = re.compile(r"\d[\d.,'\s]*\d|\d|[.,]\d+")


def parse_amount(printed: str) -> int | None:
    """Read one printed amount. Anything unclear is None, so nobody has to guess."""
    text = _tidy(printed)
    numbers = _NUMBER.findall(text)
    if len(numbers) != 1:
        return None
    minor = _minor(numbers[0])
    if minor is None:
        return None
    before, _, after = text.partition(numbers[0])
    negative = (
        any(mark in before for mark in _MINUS)
        or (after.startswith("-") and not after.startswith("-/"))
        or ("(" in before and ")" in after)
        or re.search(r"\bcr\b", after, re.IGNORECASE) is not None
    )
    return -minor if negative else minor


def amounts_in(text: str) -> set[int]:
    """Every amount in a longer piece of text, ignoring signs."""
    found = set()
    for number in re.findall(r"\d[\d.,']*\d|\d", _tidy(text)):
        minor = _minor(number)
        if minor is not None:
            found.add(minor)
    return found


def _tidy(text: str) -> str:
    text = (
        text.replace("\N{ARABIC THOUSANDS SEPARATOR}", ",")
        .replace("\N{ARABIC DECIMAL SEPARATOR}", ".")
        .replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    )
    text = unicodedata.normalize("NFKC", text)
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    # "23,650/-" is how rupee amounts are written by hand. It is not a minus.
    return _SPACES.sub(" ", text.replace("/-", "")).strip()


def _minor(number: str) -> int | None:
    number = re.sub(r"[\s']", " ", number).strip()
    last = max(number.rfind("."), number.rfind(","))
    whole, fraction = number, ""
    if last >= 0:
        tail = number[last + 1 :]
        mark = number[last]
        repeated = number.count(mark) > 1
        if len(tail) in (1, 2) and not repeated:
            whole, fraction = number[:last], tail
        elif len(tail) != 3:
            return None
        if fraction and mark in whole:
            return None
    digits = _grouped(whole)
    if digits is None:
        return None
    minor = int(digits + fraction.ljust(DIGITS, "0"))
    return minor if minor <= MAX_MINOR else None


def _grouped(whole: str) -> str | None:
    """The digits of 1234, 1,234,567 or 12,34,567. Any other grouping is refused."""
    if whole == "":
        return "0"
    if whole.isdigit():
        return whole
    marks = {c for c in whole if not c.isdigit()}
    if len(marks) != 1:
        return None
    first, *rest = whole.split(marks.pop())
    if not 1 <= len(first) <= 3 or not rest or len(rest[-1]) != 3:
        return None
    thousands = all(len(group) == 3 for group in rest)
    lakhs = len(first) <= 2 and all(len(group) == 2 for group in rest[:-1])
    return "".join([first, *rest]) if thousands or lakhs else None
