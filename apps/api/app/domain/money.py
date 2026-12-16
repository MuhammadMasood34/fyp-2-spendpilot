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
