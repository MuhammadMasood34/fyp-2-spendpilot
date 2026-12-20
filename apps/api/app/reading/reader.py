"""The one interface every model sits behind, so the provider stays a setting."""

from dataclasses import dataclass
from typing import Protocol

from app.domain.draft import LookDraft, PaymentDraft, ReceiptDraft


@dataclass(frozen=True)
class ReadHints:
    """page_text is the text inside a PDF, when there is any. It is as untrusted as the picture."""

    page_text: str | None = None


@dataclass(frozen=True)
class Usage:
    """What one call really used. Cost is in millionths of a dollar."""

    provider: str
    model: str
    prompt_version: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_micros: int
    seconds_ms: int


@dataclass(frozen=True)
class Reading:
    draft: ReceiptDraft
    usage: Usage


@dataclass(frozen=True)
class PaymentReading:
    draft: PaymentDraft
    usage: Usage


class ReadFailed(Exception):
    """The model answered, but not with something we can use. The call was still paid for."""

    def __init__(self, why: str, usage: Usage) -> None:
        super().__init__(why)
        self.why = why
        self.usage = usage


class ReaderUnavailable(Exception):
    """The provider could not be reached, or refused us. Safe to show in logs."""


class SpendingLimitReached(Exception):
    """No call was made, because it could have gone over a limit."""


class DocumentReader(Protocol):
    def worst_cost_micros(self, pages: list[bytes], hints: ReadHints) -> int:
        """The most one call could cost. Checked against the limits before calling."""

    def read(self, pages: list[bytes], hints: ReadHints) -> Reading: ...

    def read_payment(self, pages: list[bytes], hints: ReadHints) -> PaymentReading: ...

    def look(self, pages: list[bytes]) -> tuple[LookDraft | None, Usage]: ...
