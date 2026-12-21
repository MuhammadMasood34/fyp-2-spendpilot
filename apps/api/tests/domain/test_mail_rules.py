"""Receipts by email: the address names the company, and only a checked sender counts."""

from email.message import EmailMessage
from uuid import uuid4

import pytest

from app.domain.mail import attachments, company_address, company_of, proven_sender

INBOX = "receipts@gmail.com"
FROM = ["Sara Khan <Sara@Studio.example>"]


def test_an_address_leads_back_to_its_company() -> None:
    org_id = uuid4()
    address = company_address(INBOX, org_id)
    assert address.startswith("receipts+")
    assert company_of(INBOX, [f"SpendPilot <{address.upper()}>", address]) == org_id


def test_an_address_without_one_company_is_nobodys() -> None:
    two = [company_address(INBOX, uuid4()), company_address(INBOX, uuid4())]
    assert company_of(INBOX, [INBOX]) is None
    assert company_of(INBOX, two) is None
    assert company_of(INBOX, [company_address("other@gmail.com", uuid4())]) is None


@pytest.mark.parametrize(
    "result",
    [
        "mx.google.com; spf=pass smtp.mailfrom=x; dmarc=pass (p=NONE) header.from=studio.example",
        'mx.google.com; dkim=pass header.i=@studio.example header.s=s1 header.b="ab/c+d"',
        "mx.google.com; dkim=pass header.d=example header.s=s1",
    ],
)
def test_a_checked_sender_is_believed(result: str) -> None:
    assert proven_sender(FROM, [result]) == "sara@studio.example"


@pytest.mark.parametrize(
    "results",
    [
        [],
        ["mx.google.com; spf=pass smtp.mailfrom=sara@studio.example"],
        ["mx.google.com; dkim=pass header.i=@evil.example; dmarc=fail header.from=studio.example"],
        ["mx.google.com; dkim=pass header.i=@evil.example"],
        ["evil.example; dmarc=pass header.from=studio.example"],
        # A header the sender wrote sits below Gmail's own.
        ["mx.google.com; spf=none", "mx.google.com; dmarc=pass header.from=studio.example"],
        ['mx.google.com; spf=pass smtp.mailfrom="x; dmarc=pass header.from=studio.example"'],
    ],
)
def test_a_sender_who_could_be_faked_is_not(results: list[str]) -> None:
    assert proven_sender(FROM, results) is None


def test_two_senders_are_nobody() -> None:
    result = "mx.google.com; dmarc=pass header.from=studio.example"
    assert proven_sender(["a@studio.example, b@studio.example"], [result]) is None


def test_files_are_taken_and_logos_are_not() -> None:
    message = EmailMessage()
    message.set_content("The bill is attached.")
    message.add_attachment(b"%PDF-", maintype="application", subtype="pdf", filename="bill.pdf")
    message.add_attachment(b"x", maintype="text", subtype="csv", filename="list.csv")
    message.add_attachment(b"logo", maintype="image", subtype="png", disposition="inline")
    message.add_attachment(b"p" * 40_000, maintype="image", subtype="jpeg", disposition="inline")
    assert [file.name for file in attachments(message)] == ["bill.pdf", "Emailed receipt.jpg"]
