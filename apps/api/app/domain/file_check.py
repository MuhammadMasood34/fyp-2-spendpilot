"""The receipt check: "No problems found", or "Check this" with short reasons.

One strong reason is enough. Weak reasons need two. Missing photo details are normal, because chat
apps remove them, and a missing bank payment is normal too: neither is a reason. The check never
blocks saving, and a person decides. Words never accuse anyone: they say what was found.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

# The card or exchange fee a bank may add to a converted amount, as in matching.
FEE_LIMIT = Decimal("0.06")
WEAK_NEEDED = 2

# Text in a file that talks to a machine instead of describing a purchase.
_INSTRUCTIONS = re.compile(
    r"ignore (?:all |your |the )?(?:previous |above )?instructions|"
    r"note to (?:ai|the ai|assistant|language model)|ai systems?:|"
    r"\byou are (?:an? )?(?:ai|assistant|language model)\b|system prompt|"
    r"mark (?:this|it) (?:invoice |receipt )?as (?:approved|paid)|"
    r"(?:set|change) the total to",
    re.IGNORECASE,
)
# Software that edits pictures or documents, as named in a file's own details.
EDITORS = (
    "photoshop",
    "gimp",
    "pixelmator",
    "affinity",
    "paint.net",
    "lightroom",
    "snapseed",
    "picsart",
    "canva",
    "illustrator",
    "inkscape",
    "acrobat pro",
    "pdf editor",
    "foxit phantompdf",
    "sejda",
    "ilovepdf",
    "smallpdf",
)
# Content Credentials values that say a model made or changed the picture.
AI_SOURCES = ("trainedalgorithmicmedia", "compositewithtrainedalgorithmicmedia")


@dataclass(frozen=True)
class Reason:
    code: str
    strong: bool
    words: str


Verdict = Literal["fine", "check"]


def verdict(reasons: Iterable[Reason]) -> Verdict:
    found = list(reasons)
    if any(reason.strong for reason in found):
        return "check"
    return "check" if sum(1 for reason in found if not reason.strong) >= WEAK_NEEDED else "fine"


def has_instructions(text: str | None) -> bool:
    return bool(text) and _INSTRUCTIONS.search(text or "") is not None


def editor_named(*details: str | None) -> str | None:
    """The editing software a file's details name, if any."""
    for detail in details:
        low = (detail or "").lower()
        for editor in EDITORS:
            if editor in low:
                return detail
    return None


def pdf_date(text: str | None) -> str | None:
    """ "D:20261216173450+00'00'" as "20261216173450", comparable as text."""
    found = re.match(r"D?:?(\d{14})", (text or "").strip())
    return found.group(1) if found else None


def pdf_changed(created: str | None, modified: str | None, saves: int) -> bool:
    """Saved again after it was made: a later change date, or more than one save in the file."""
    first, last = pdf_date(created), pdf_date(modified)
    if first and last and last > first:
        return True
    return saves > 1


def ai_made(manifest: Mapping[str, Any] | None) -> bool:
    """Whether signed Content Credentials say a model made the picture."""
    if not manifest:
        return False
    text = re.sub(r"[^a-z]", "", str(manifest).lower())
    return any(source in text for source in AI_SOURCES)


def bank_gap(expected_minor: int, bank_minor: int, *, converted: bool) -> int | None:
    """How far the bank payment is from what the receipt explains, or None when it fits.

    expected_minor is the receipt's total in the bank's currency, at that day's rate when it was
    converted. Same currency: the bank may drop the paisa. Converted: the bank may add a card fee
    of up to 6%, and never take less, apart from rounding.
    """
    gap = bank_minor - expected_minor
    if not converted:
        return None if abs(gap) < 100 else gap
    if expected_minor <= 0:
        return None
    if -100 < gap <= FEE_LIMIT * expected_minor:
        return None
    return gap


def future(on: date | None, today: date) -> bool:
    return on is not None and on > today


def long_before(on: date | None, added: date) -> bool:
    """More than a year before the file was added: often a misread year, like a 6 read as a 1.

    A year before 29 February is 28 February.
    """
    if on is None:
        return False
    day = 28 if (added.month, added.day) == (2, 29) else added.day
    return on < added.replace(year=added.year - 1, day=day)
