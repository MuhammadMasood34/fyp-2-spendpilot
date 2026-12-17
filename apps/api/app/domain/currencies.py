"""Which currency a document is in. A bare "$" or "Rs" belongs to several countries."""

import re
from collections.abc import Collection
from dataclasses import dataclass

from app.domain.money import Currency

_C = Currency
# Longer symbols first, so "CA$" is not read as "$".
_SYMBOLS: list[tuple[str, frozenset[Currency]]] = [
    (r"US\$", frozenset({_C.USD})),
    (r"CA?\$", frozenset({_C.CAD})),
    (r"AU?\$", frozenset({_C.AUD})),
    (r"SG?\$", frozenset({_C.SGD})),
    (r"\$", frozenset({_C.USD, _C.CAD, _C.AUD, _C.SGD})),
    ("€", frozenset({_C.EUR})),
    ("£", frozenset({_C.GBP})),
    ("₹", frozenset({_C.INR})),
    (r"₨|\brs\b", frozenset({_C.PKR, _C.INR})),
    (r"\bdhs?\b|د\.إ", frozenset({_C.AED})),
    (r"\bsr\b|﷼", frozenset({_C.SAR})),
]


@dataclass(frozen=True)
class Settled:
    currency: Currency
    sure: bool


def printed_currencies(text: str) -> frozenset[Currency]:
    """The currencies the text could mean. A printed code beats any symbol."""
    codes = {
        code for code in Currency if re.search(rf"(?<![A-Za-z]){code}(?![A-Za-z])", text, re.I)
    }
    if codes:
        return frozenset(codes)
    for symbol, currencies in _SYMBOLS:
        if re.search(symbol, text, re.IGNORECASE):
            return currencies
    return frozenset()


def settle_currency(
    said: str | None, evidence: str, *, vendor_used: Collection[Currency], base: Currency
) -> Settled:
    """Decide the currency from what is printed, then this vendor's past, then the organization."""
    claimed = printed_currencies(said or "")
    printed = printed_currencies(evidence)
    options = printed or claimed
    if len(options) == 1:
        only = next(iter(options))
        return Settled(only, sure=bool(printed) and (not claimed or only in claimed))
    if not options:
        return Settled(base, sure=False)
    from_vendor = options & set(vendor_used)
    if len(from_vendor) == 1:
        return Settled(next(iter(from_vendor)), sure=True)
    if base in options:
        return Settled(base, sure=True)
    if len(claimed) == 1 and claimed <= options:
        return Settled(next(iter(claimed)), sure=False)
    return Settled(min(options, key=list(Currency).index), sure=False)
