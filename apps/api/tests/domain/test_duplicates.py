from dataclasses import replace
from datetime import date
from uuid import UUID

from app.domain.duplicates import DuplicateReason, Fingerprint, find_duplicate

RIDE = Fingerprint(
    document_id=UUID(int=1),
    image_hash="0" * 64,
    vendor_id=UUID(int=9),
    issued_on=date(2026, 12, 9),
    currency="PKR",
    total_minor=385000,
)
PHOTO = replace(RIDE, document_id=UUID(int=2), image_hash="f" * 64)


def test_the_same_details_in_another_picture() -> None:
    assert find_duplicate(PHOTO, [RIDE]) == (RIDE, DuplicateReason.SAME_DETAILS)


def test_any_different_detail_is_a_different_receipt() -> None:
    for change in (
        {"vendor_id": UUID(int=8)},
        {"issued_on": date(2026, 12, 8)},
        {"currency": "USD"},
        {"total_minor": 385001},
    ):
        assert find_duplicate(replace(PHOTO, **change), [RIDE]) is None


def test_missing_details_never_match_each_other() -> None:
    blank = replace(RIDE, vendor_id=None, issued_on=None, total_minor=None, image_hash=None)
    assert find_duplicate(replace(blank, document_id=UUID(int=3)), [blank]) is None


def test_the_same_picture_when_the_details_could_not_be_read() -> None:
    unread = replace(RIDE, document_id=UUID(int=3), image_hash="1" + "0" * 63, total_minor=None)
    assert find_duplicate(unread, [RIDE]) == (RIDE, DuplicateReason.SAME_IMAGE)


def test_two_invoices_from_one_template_are_not_duplicates() -> None:
    next_month = replace(RIDE, document_id=UUID(int=3), issued_on=date(2026, 11, 9))
    assert find_duplicate(next_month, [RIDE]) is None


def test_a_document_is_not_its_own_duplicate() -> None:
    assert find_duplicate(RIDE, [RIDE]) is None
