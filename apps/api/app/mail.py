"""Receipts by email. Start it with: python -m app.mail

A program of its own: if it stops, uploads and reading carry on. It looks in one Gmail inbox for
unread emails sent to a company's own address, and adds their files as if the sender had uploaded
them. Only people who already belong to that company can add anything, and nothing is approved here.

An email that was dealt with is marked as read. Mark it as unread to try it again: a file that is
already there is never added twice. Other emails in the inbox are left as they are.
"""

import contextlib
import hashlib
import imaplib
import logging
import math
import re
import ssl
import sys
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from email import message_from_bytes
from email.message import Message
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app import audit
from app.config import MailSettings, SetupError, load_mail_settings, load_settings
from app.db import act_as, check_database, make_engine, make_sessions
from app.domain.cards import mask_card_numbers
from app.domain.invitations import normalize_email
from app.domain.mail import Attachment, attachments, company_of, proven_sender
from app.jobs import ReadingQueue
from app.models import Document
from app.reading.prepare import UnusableFile, inspect
from app.repositories.receipts import DocumentRepository
from app.repositories.simple import SimpleRepository
from app.repositories.tenant import lock
from app.routers.documents import UPLOADS_PER_HOUR
from app.storage import Storage, StorageError

log = logging.getLogger("spendpilot.mail")

LOOK_EVERY_SECONDS = 30
# After a lost connection, or a file that could not be saved just now.
AGAIN_SECONDS = 60
# Gmail locks an account that keeps trying a wrong password.
AFTER_REFUSAL_SECONDS = 600
# Older unread emails were there before and are not receipts for us.
DAYS_BACK = 14
MAX_EMAIL_BYTES = 40 * 1024 * 1024
MAX_FILES = 10
# Where the address it was sent to can be. Delivered-To also covers a blind copy.
SENT_TO = ("Delivered-To", "To", "Cc")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class TryLater(Exception):
    """This person has added as many receipts as an hour allows."""


def headers(message: Message, *names: str) -> list[str]:
    return [" ".join(str(value).split()) for name in names for value in message.get_all(name) or []]


class Intake:
    """Adds the receipts in an email to the company it was sent to."""

    def __init__(self, sessions: sessionmaker[Session], storage: Storage, inbox: str) -> None:
        self._sessions = sessions
        self._storage = storage
        self._inbox = inbox
        self._queue = ReadingQueue()

    def take(self, raw: bytes) -> int | None:
        """How many receipts were added. None when the email isn't from one of the company's own."""
        message = message_from_bytes(raw)
        org_id = company_of(self._inbox, headers(message, *SENT_TO))
        sender = proven_sender(headers(message, "From"), headers(message, "Authentication-Results"))
        if org_id is None or sender is None:
            return None
        person_id = self._member(org_id, sender)
        if person_id is None:
            return None
        files = attachments(message)[:MAX_FILES]
        return sum(self._add(org_id, person_id, file) for file in files)

    def _member(self, org_id: UUID, email: str) -> UUID | None:
        with self._transaction(org_id) as session:
            for user_id, _, address, _ in SimpleRepository(session, org_id).members():
                if normalize_email(address) == email:
                    return user_id
        return None

    def _add(self, org_id: UUID, person_id: UUID, file: Attachment) -> bool:
        """The same steps as an upload: check the file, store it, then start reading it."""
        try:
            facts = inspect(file.content)
        except UnusableFile as problem:
            log.info("Left out a file that can't be read here: %s", problem.code)
            return False
        sha256 = hashlib.sha256(file.content).hexdigest()
        with self._transaction(org_id, person_id) as session:
            documents = DocumentRepository(session, org_id)
            if documents.by_sha256(sha256) is not None:
                return False
            if documents.added_in_last_hour(person_id) >= UPLOADS_PER_HOUR:
                raise TryLater
        # No transaction stays open while storage is being waited for.
        path = f"{org_id}/{person_id}/{uuid4()}"
        self._storage.save(path, file.content, facts.content_type)
        added = False
        try:
            with self._transaction(org_id, person_id) as session:
                lock(session, "document", org_id, sha256)
                documents = DocumentRepository(session, org_id)
                if documents.by_sha256(sha256) is None:
                    document = documents.add(
                        Document(
                            storage_path=path,
                            sha256=sha256,
                            source="email",
                            uploaded_by=person_id,
                            status="uploaded",
                            file_name=mask_card_numbers(file.name)[:200],
                            content_type=facts.content_type,
                            size_bytes=len(file.content),
                            page_count=facts.page_count,
                            project_id=None,
                            kind="receipt",
                        )
                    )
                    audit.record(
                        session,
                        org_id=org_id,
                        actor_id=person_id,
                        action="document.added",
                        entity_id=document.id,
                        after=audit.snapshot(document),
                    )
                    self._queue.add(session, org_id=org_id, document_id=document.id, attempt=1)
                    added = True
        except Exception:
            added = False
            raise
        finally:
            if not added:
                self._storage.delete([path])
        return added

    @contextlib.contextmanager
    def _transaction(self, org_id: UUID, person_id: UUID | None = None) -> Iterator[Session]:
        with self._sessions() as session, session.begin():
            act_as(session, user_id=person_id, org_id=org_id)
            yield session


class Mailbox:
    """The Gmail inbox, over IMAP. Looking at an email never marks it as read."""

    def __init__(self, settings: MailSettings) -> None:
        # Without a context of its own, imaplib would not check who it is talking to.
        self._imap = imaplib.IMAP4_SSL(
            settings.mail_host, ssl_context=ssl.create_default_context(), timeout=30
        )
        # Google shows an app password in four groups. The spaces are not part of it.
        password = settings.mail_app_password.get_secret_value().replace(" ", "")
        self._imap.login(settings.mail_address, password)

    def unread(self, since: date) -> list[str]:
        self._imap.select("INBOX")
        day = f"{since.day:02}-{MONTHS[since.month - 1]}-{since.year}"
        _, found = self._imap.uid("SEARCH", "UNSEEN", "SINCE", day)
        uids: bytes = found[0] or b""
        return uids.decode().split()

    def look(self, uid: str) -> tuple[Message, int]:
        """An email's headers, and its size in bytes."""
        _, data = self._imap.uid("FETCH", uid, "(RFC822.SIZE BODY.PEEK[HEADER])")
        plain = b" ".join(item[0] if isinstance(item, tuple) else item for item in data if item)
        size = re.search(rb"RFC822\.SIZE (\d+)", plain)
        return message_from_bytes(_literal(data)), int(size[1]) if size else 0

    def whole(self, uid: str) -> bytes:
        _, data = self._imap.uid("FETCH", uid, "(BODY.PEEK[])")
        return _literal(data)

    def mark_read(self, uid: str) -> None:
        self._imap.uid("STORE", uid, "+FLAGS", r"(\Seen)")

    def close(self) -> None:
        with contextlib.suppress(OSError, imaplib.IMAP4.error):
            self._imap.logout()


def _literal(data: list[Any]) -> bytes:
    return next((bytes(item[1]) for item in data if isinstance(item, tuple)), b"")


def one_round(mailbox: Mailbox, intake: Intake, inbox: str, skip: dict[str, float]) -> None:
    """Look once. skip holds emails to leave alone, and until when, so none is fetched for ever."""
    for uid in mailbox.unread(datetime.now(UTC).date() - timedelta(days=DAYS_BACK)):
        if skip.get(uid, 0) > time.monotonic():
            continue
        message, size = mailbox.look(uid)
        if company_of(inbox, headers(message, *SENT_TO)) is None or size > MAX_EMAIL_BYTES:
            skip[uid] = math.inf
            continue
        raw = mailbox.whole(uid)
        try:
            added = intake.take(raw)
        except (TryLater, StorageError, DBAPIError) as problem:
            log.warning("An email has to wait: %s", type(problem).__name__)
            skip[uid] = time.monotonic() + AFTER_REFUSAL_SECONDS
            continue
        except Exception as problem:
            # Its text could quote the email, so only the kind of problem is written down.
            log.error("An email could not be read: %s", type(problem).__name__)
            skip[uid] = math.inf
            continue
        if added is None:
            log.info("Left an email alone: its sender isn't a proven member of that company")
            skip[uid] = math.inf
            continue
        mailbox.mark_read(uid)
        skip.pop(uid, None)
        log.info("Added %s receipt(s) from an email", added)


def watch(settings: MailSettings, intake: Intake) -> None:
    """Look every half minute, for ever. A lost connection is made again."""
    skip: dict[str, float] = {}
    while True:
        try:
            mailbox = Mailbox(settings)
        except imaplib.IMAP4.error:
            log.error("Gmail refused the sign-in. Check MAIL_ADDRESS and MAIL_APP_PASSWORD.")
            time.sleep(AFTER_REFUSAL_SECONDS)
            continue
        except OSError as problem:
            log.warning("Gmail can't be reached (%s)", type(problem).__name__)
            time.sleep(AGAIN_SECONDS)
            continue
        log.info("Looking for receipts in the inbox")
        try:
            while True:
                one_round(mailbox, intake, settings.mail_address, skip)
                time.sleep(LOOK_EVERY_SECONDS)
        except (OSError, imaplib.IMAP4.error) as problem:
            log.warning("Lost the inbox (%s). Connecting again soon", type(problem).__name__)
        finally:
            mailbox.close()
        time.sleep(AGAIN_SECONDS)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings, mail = load_settings(), load_mail_settings()
        engine = make_engine(
            settings.database_url.get_secret_value(), variable="DATABASE_URL", pool_size=1
        )
        check_database(engine)
    except SetupError as problem:
        sys.exit(f"\n{problem}\n")
    storage = Storage(settings.supabase_url, settings.supabase_secret_key.get_secret_value())
    try:
        watch(mail, Intake(make_sessions(engine), storage, mail.mail_address))
    except KeyboardInterrupt:
        log.info("Stopped")
    finally:
        storage.close()
        engine.dispose()


if __name__ == "__main__":
    main()
