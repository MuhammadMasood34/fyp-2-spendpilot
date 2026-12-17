"""Is this the same receipt as one we already have?

The exact same file is caught earlier, by its SHA-256.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

# Of 256 bits. The same photo saved again at another size or quality stays well under this.
SAME_IMAGE = 10


class DuplicateReason(StrEnum):
    SAME_IMAGE = "same_image"
    SAME_DETAILS = "same_details"
    KEPT = "kept"  # A person looked and decided both are real.


@dataclass(frozen=True)
class Fingerprint:
    document_id: UUID
    image_hash: str | None
    vendor_id: UUID | None
    issued_on: date | None
    currency: str | None
    total_minor: int | None


def image_distance(one: str, two: str) -> int:
    return (int(one, 16) ^ int(two, 16)).bit_count()


def find_duplicate(
    new: Fingerprint, others: Iterable[Fingerprint]
) -> tuple[Fingerprint, DuplicateReason] | None:
    """Same vendor, date and amount, or an image that looks the same and says nothing different."""
    looks_same = None
    for other in others:
        if other.document_id == new.document_id:
            continue
        if _same_details(new, other):
            return other, DuplicateReason.SAME_DETAILS
        if looks_same is None and _same_image(new, other):
            looks_same = other
    return (looks_same, DuplicateReason.SAME_IMAGE) if looks_same else None


def _same_details(one: Fingerprint, two: Fingerprint) -> bool:
    details = [(x.vendor_id, x.issued_on, x.currency, x.total_minor) for x in (one, two)]
    return None not in details[0] and details[0] == details[1]


def _same_image(one: Fingerprint, two: Fingerprint) -> bool:
    if one.image_hash is None or two.image_hash is None:
        return False
    if image_distance(one.image_hash, two.image_hash) > SAME_IMAGE:
        return False
    # Two invoices from one template look alike. A different date or total means they are not
    # the same receipt.
    pairs = ((one.issued_on, two.issued_on), (one.total_minor, two.total_minor))
    return not any(a is not None and b is not None and a != b for a, b in pairs)
