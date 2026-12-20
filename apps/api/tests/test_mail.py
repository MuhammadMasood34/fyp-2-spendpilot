"""An email becomes a receipt to check, only for someone who belongs to that company."""

from collections.abc import Iterator
from email.message import EmailMessage
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.domain.mail import company_address
from app.mail import Intake
from app.storage import Storage
from tests.conftest import SECRET_KEY, MakePerson, Person, Signer
from tests.desk import sample

INBOX = "receipts@gmail.com"


@pytest.fixture
def intake(signer: Signer, app_sessions: sessionmaker[Session]) -> Iterator[Intake]:
    storage = Storage(signer.url, SECRET_KEY)
    yield Intake(app_sessions, storage, INBOX)
    storage.close()


def letter(sender: Person, org_id: UUID | None, *, checked: bool = True) -> bytes:
    assert org_id is not None
    message = EmailMessage()
    domain = sender.email.partition("@")[2]
    verdict = "pass" if checked else "fail"
    message["Authentication-Results"] = f"mx.google.com; dmarc={verdict} header.from={domain}"
    message["From"] = sender.email
    message["To"] = company_address(INBOX, org_id)
    message["Subject"] = "Receipt"
    message.set_content("Here it is.")
    message.add_attachment(
        sample("01-cloudharbor-dec.pdf"),
        maintype="application",
        subtype="pdf",
        filename="cloud.pdf",
    )
    return message.as_bytes()


def test_a_members_email_is_added_once(owner: MakePerson, intake: Intake) -> None:
    boss = owner("Mail Studio")
    raw = letter(boss, boss.org_id)
    assert intake.take(raw) == 1
    (row,) = boss.get("/v1/documents").json()["items"]
    assert (row["file_name"], row["status"]) == ("cloud.pdf", "uploaded")
    assert intake.take(raw) == 0, "the same file again adds nothing"
    assert len(boss.get("/v1/documents").json()["items"]) == 1


def test_strangers_and_faked_senders_add_nothing(owner: MakePerson, intake: Intake) -> None:
    boss, stranger = owner("Mail Studio"), owner("Another Studio")
    assert intake.take(letter(stranger, boss.org_id)) is None
    assert intake.take(letter(boss, boss.org_id, checked=False)) is None
    assert boss.get("/v1/documents").json()["items"] == []
