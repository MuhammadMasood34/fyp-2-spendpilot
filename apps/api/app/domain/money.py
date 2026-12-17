"""Money as whole minor units plus a currency code. There are no floats here."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Far above any real cost, and below 2**53 so a browser holds it exactly.
MAX_MINOR = 10**15

MinorUnits = Annotated[int, Field(strict=True, ge=0, le=MAX_MINOR)]


class Currency(StrEnum):
    """Supported currencies. The web app knows how to write each one."""

    PKR = "PKR"
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    AED = "AED"
    SAR = "SAR"
    INR = "INR"
    SGD = "SGD"
    CAD = "CAD"
    AUD = "AUD"


class Money(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    amount_minor: MinorUnits
    currency: Currency


class SignedMoney(BaseModel):
    """Money that may be negative, because credit notes and refunds are."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    amount_minor: Annotated[int, Field(strict=True, ge=-MAX_MINOR, le=MAX_MINOR)]
    currency: Currency


_SYMBOLS = {
    Currency.PKR: "Rs ",
    Currency.USD: "$",
    Currency.EUR: "€",
    Currency.GBP: "£",
    Currency.INR: "₹",
    Currency.SGD: "S$",
    Currency.CAD: "CA$",
    Currency.AUD: "A$",
}


def show_money(amount_minor: int, currency: Currency) -> str:
    """The same writing as the web app's formatMoney: "Rs 23,650" and "$638.42"."""
    whole, cents = divmod(abs(amount_minor), 100)
    symbol = _SYMBOLS.get(currency, f"{currency} ")
    decimals = "" if cents == 0 and currency is Currency.PKR else f".{cents:02}"
    return f"{'-' if amount_minor < 0 else ''}{symbol}{whole:,}{decimals}"
