"""Different spellings of one vendor.

Names join by themselves only when their cleaned forms are equal. When they are only similar, a
person is asked.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from uuid import UUID

SIMILAR = 0.82

_ENDINGS = frozenset(
    {"ab", "ag", "bv", "co", "company", "corp", "corporation", "fze", "gmbh", "inc"}
    | {"incorporated", "limited", "llc", "llp", "ltd", "plc", "private", "pte", "pty", "pvt"}
    | {"sa", "sarl", "smc", "srl"}
)
# Card processors put their own name first and the shop after the star.
_PROCESSORS = frozenset({"sq", "tst", "paypal", "pp", "sp"})


@dataclass(frozen=True)
class KnownVendor:
    id: UUID
    name: str
    aliases: Sequence[str] = ()


def tidy_name(name: str) -> str:
    """The name to show: one line, single spaces, no edge punctuation."""
    return " ".join(unicodedata.normalize("NFKC", name).split()).strip(" ,;:|-*")[:120]


def clean_name(name: str) -> str:
    """The form two spellings are compared in."""
    text = unicodedata.normalize("NFKC", name).casefold()
    before, star, after = text.partition("*")
    if star and before.strip():
        text = after if before.strip() in _PROCESSORS and after.strip() else before
    text = re.sub("[.'\N{RIGHT SINGLE QUOTATION MARK}]", "", text)
    words = re.sub(r"[^\w]+|_", " ", text.replace("&", " and ")).split()
    while len(words) > 1 and words[-1] in _ENDINGS:
        words.pop()
    return " ".join(words)


def find_vendor(name: str, vendors: Iterable[KnownVendor]) -> KnownVendor | None:
    """The vendor with this spelling. A spelling someone taught wins over a vendor's own name."""
    wanted = clean_name(name)
    if not wanted:
        return None
    by_name = None
    for vendor in vendors:
        if any(clean_name(alias) == wanted for alias in vendor.aliases):
            return vendor
        if by_name is None and clean_name(vendor.name) == wanted:
            by_name = vendor
    return by_name


def similar_vendor(name: str, vendors: Iterable[KnownVendor]) -> KnownVendor | None:
    """The closest vendor that is probably the same one. Only ever a suggestion."""
    wanted = clean_name(name)
    best: tuple[float, KnownVendor] | None = None
    for vendor in vendors:
        for spelling in (vendor.name, *vendor.aliases):
            score = _likeness(wanted, clean_name(spelling))
            if score >= SIMILAR and (best is None or score > best[0]):
                best = (score, vendor)
    return best[1] if best else None


def _likeness(one: str, two: str) -> float:
    if not one or not two or one == two:
        return 0.0
    short, long = sorted((one.split(), two.split()), key=len)
    if long[: len(short)] == short and len("".join(short)) >= 4:
        return 0.95
    return SequenceMatcher(None, one, two).ratio()
