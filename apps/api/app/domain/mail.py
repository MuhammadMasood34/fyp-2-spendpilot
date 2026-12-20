"""Rules for receipts sent by email: whose address it is, who really sent it, and which files count.

Every company has its own version of one inbox, "name+code@gmail.com". Gmail delivers them all to
the same place, and the code says which company a receipt is for.
"""

import base64
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from email.message import Message
from email.utils import getaddresses
from uuid import UUID

# Who checked the sender. Only Gmail's own header is believed, and it puts it above all others.
CHECKED_BY = "mx.google.com"
TYPES = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
# Logos in signatures are small pictures inside the text. A photo of a receipt is larger.
SMALLEST_INSIDE_TEXT = 30_000

_COMMENT = re.compile(r"\([^()]*\)")
# A sender chooses some of the text Gmail repeats in quotes, so nothing in quotes is believed.
_QUOTED = re.compile(r'"(?:\\.|[^"\\])*"')


@dataclass(frozen=True)
class Attachment:
    name: str
    content: bytes


def company_address(inbox: str, org_id: UUID) -> str:
    name, _, domain = inbox.strip().lower().partition("@")
    code = base64.b32encode(org_id.bytes).decode().rstrip("=").lower()
    return f"{name}+{code}@{domain}"


def company_of(inbox: str, headers: Iterable[str]) -> UUID | None:
    """The company an email was sent to. None when it names none, or more than one."""
    name, _, domain = inbox.strip().lower().partition("@")
    address = re.compile(
        rf"(?<![\w.+-]){re.escape(name)}\+([a-z2-7]{{26}})@{re.escape(domain)}(?![\w.-])"
    )
    codes = {code for header in headers for code in address.findall(header.lower())}
    if len(codes) != 1:
        return None
    return UUID(bytes=base64.b32decode(f"{codes.pop().upper()}======"))


def proven_sender(senders: Sequence[str], results: Sequence[str]) -> str | None:
    """The sender's address, only when Gmail checked that it wasn't faked.

    results are the Authentication-Results headers, from the top. Anyone can write one into an
    email they send, but Gmail puts its own above those.
    """
    addresses = [address for _, address in getaddresses(list(senders)) if address]
    if len(addresses) != 1 or not results:
        return None
    sender = addresses[0].strip().lower()
    domain = sender.rpartition("@")[2]
    said = _without_comments(_QUOTED.sub(" ", results[0])).lower()
    checked_by, *checks = said.split(";")
    if not domain or checked_by.split()[:1] != [CHECKED_BY]:
        return None
    if '"' in said or "dmarc=fail" in said.split():
        return None
    return sender if any(_passes(check, domain) for check in checks) else None


def _passes(check: str, domain: str) -> bool:
    words = check.split()
    if "dmarc=pass" in words:
        return f"header.from={domain}" in words
    if "dkim=pass" not in words:
        return False
    signed = [word.rpartition("@")[2] for word in words if word.startswith("header.i=")]
    signed += [word.removeprefix("header.d=") for word in words if word.startswith("header.d=")]
    return any(by and (domain == by or domain.endswith(f".{by}")) for by in signed)


def _without_comments(text: str) -> str:
    while True:
        shorter = _COMMENT.sub(" ", text)
        if shorter == text:
            return text
        text = shorter


def attachments(message: Message) -> list[Attachment]:
    """The PDFs and photos in an email, forwarded emails included."""
    found = []
    for part in message.walk():
        kind = part.get_content_type()
        name = " ".join((part.get_filename() or "").split())
        ending = name.lower().rpartition(".")[2]
        if part.is_multipart() or not (kind in TYPES or ending in (*TYPES.values(), "jpeg")):
            continue
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes) or not content:
            continue
        inside_text = part.get_content_disposition() != "attachment" and kind.startswith("image/")
        if inside_text and len(content) < SMALLEST_INSIDE_TEXT:
            continue
        found.append(Attachment(name or f"Emailed receipt.{TYPES.get(kind, 'pdf')}", content))
    return found
