"""What a model may say about a document. Anything outside this shape is ignored.

Amounts, the date and the currency are text as printed. Code turns them into values and decides
whether to believe them, so the model never rounds, converts or judges its own work.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.cards import mask_card_numbers

FieldName = Literal["vendor", "issued_on", "currency", "total", "tax"]
Legible = Literal["clear", "partly", "no"]
DraftKind = Literal["receipt", "invoice", "credit_note", "not_a_receipt"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(_Strict):
    text: str
    amount: str = Field(description="Exactly as printed, including any minus sign")


class FieldNote(_Strict):
    field: FieldName
    evidence: str = Field(description="The exact text on the document this was read from")
    page: int = Field(description="Page number, starting at 1")
    legible: Legible


class ReceiptDraft(_Strict):
    kind: DraftKind
    vendor: str | None
    issued_on: str | None = Field(description="YYYY-MM-DD")
    currency: str | None = Field(
        description="Three-letter code if one is printed, otherwise the symbol as printed"
    )
    total: str | None = Field(description="Exactly as printed, including any minus sign")
    tax: str | None = Field(description="Exactly as printed, or null when no tax is printed")
    invoice_number: str | None
    lines: list[Line]
    notes: list[FieldNote]

    def note(self, field: FieldName) -> FieldNote | None:
        """The note for a field. If there are several, the least legible one."""
        order = {"no": 0, "partly": 1, "clear": 2}
        notes = [note for note in self.notes if note.field == field]
        return min(notes, key=lambda note: order[note.legible], default=None)

    def without_card_numbers(self) -> "ReceiptDraft":
        """Every piece of text with long card numbers masked. Call this before saving anything."""

        def clean(value: object) -> object:
            if isinstance(value, str):
                return mask_card_numbers(value)
            if isinstance(value, list):
                return [clean(item) for item in value]
            if isinstance(value, dict):
                return {name: clean(item) for name, item in value.items()}
            return value

        return ReceiptDraft.model_validate(clean(self.model_dump()))


class PaymentDraft(_Strict):
    """What a model may say about a payment proof, such as a bank app's screenshot. Text as
    printed: code turns it into values and compares them with the bank."""

    kind: Literal["payment", "not_a_payment"]
    amount: str | None = Field(description="Exactly as printed, with separators and symbol")
    currency: str | None = Field(
        description="Three-letter code if one is printed, otherwise the symbol as printed"
    )
    paid_on: str | None = Field(description="YYYY-MM-DD")
    reference: str | None = Field(description="The transaction ID or reference, as printed")
    sender: str | None = Field(description="Who sent the money, as printed")
    receiver: str | None = Field(description="Who received the money, as printed")

    def without_card_numbers(self) -> "PaymentDraft":
        return PaymentDraft.model_validate(
            {
                key: mask_card_numbers(value) if isinstance(value, str) else value
                for key, value in self.model_dump().items()
            }
        )


class LookDraft(_Strict):
    """One cheap look at how a document is drawn. Only a hint: a person decides."""

    fonts_differ: bool = Field(description="Some digits or words use a different font or size")
    spacing_uneven: bool = Field(description="Some characters or numbers are spaced unevenly")
    misaligned: bool = Field(description="Some text or numbers sit off the line or column")
    where: str | None = Field(description="In a few words, where on the document, or null")
