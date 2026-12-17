"""Dates as printed on paper, and whether one makes sense on a receipt."""

import re
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# A vendor in a later time zone can already be in tomorrow.
AHEAD = timedelta(days=1)
OLDEST = timedelta(days=366)

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_YEAR_FIRST = re.compile(r"(?<!\d)(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})(?!\d)")
_YEAR_LAST = re.compile(r"(?<!\d)(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})(?!\d)")
_DAY_MONTH = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[-/. ]*{_MONTH}[-/., ]*(\d{{4}}|\d{{2}})(?!\d)"
)
_MONTH_DAY = re.compile(
    rf"\b{_MONTH}[-/. ]*(\d{{1,2}})(?:st|nd|rd|th)?[-/., ]+(\d{{4}}|\d{{2}})(?!\d)"
)


def real_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def parse_iso(text: str) -> date | None:
    """Only YYYY-MM-DD. An impossible date such as 2026-02-30 is None."""
    found = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text.strip())
    return real_date(*(int(part) for part in found.groups())) if found else None


def possible_dates(text: str) -> set[date]:
    """Every date the text could mean. "03/04/2026" gives two, because nobody can tell."""
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).lower()
    text = re.sub("[\N{HYPHEN}-\N{HORIZONTAL BAR}\N{MINUS SIGN}]", "-", text)
    found: set[date | None] = set()
    for year, month, day in _YEAR_FIRST.findall(text):
        found.add(real_date(int(year), int(month), int(day)))
    for first, second, year in _YEAR_LAST.findall(text):
        found.add(real_date(int(year), int(second), int(first)))
        found.add(real_date(int(year), int(first), int(second)))
    for day, month, year in _DAY_MONTH.findall(text):
        found.add(real_date(int(year), _MONTHS.index(month) + 1, int(day)))
    for month, day, year in _MONTH_DAY.findall(text):
        found.add(real_date(int(year), _MONTHS.index(month) + 1, int(day)))
    return {item for item in found if item is not None}


def today_in(timezone: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(timezone)).date()


def in_future(day: date, today: date) -> bool:
    return day > today + AHEAD


def too_old(day: date, today: date) -> bool:
    return day < today - OLDEST
