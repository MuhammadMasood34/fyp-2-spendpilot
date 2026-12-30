"""Adding receipts, following them while they are read, and settling possible duplicates.

A member sees only what they added. For them, everything else looks like it does not exist.
"""

import hashlib
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Query, Request, Response

from app import audit, sample
from app.approvals import Approvals
from app.context import OrgCaller, OrgCallerDep
from app.domain.cards import mask_card_numbers
from app.domain.checks import FIELDS
from app.domain.duplicates import DuplicateReason
from app.domain.money import Currency, SignedMoney
from app.errors import ApiError, not_found
from app.jobs import waiting
from app.models import Document, DocumentEvent
from app.payments import add_proof
from app.reading.job import ReadDocument, page_path
from app.reading.prepare import MAX_BYTES, PDF, UnusableFile, inspect
from app.receipts import READ_AGAIN, ReceiptBook
from app.repositories.receipts import (
    BEING_READ,
    OPEN,
    DocumentRepository,
    EventRepository,
    InboxRow,
    ProjectNameRepository,
)
from app.repositories.tenant import lock
from app.review import receipt_match, receipt_out
from app.routers.bank import bank_of
from app.schemas import (
    DocumentAdded,
    DocumentIn,
    DocumentOut,
    DocumentPage,
    DocumentRow,
    DocumentStatus,
    DuplicateOut,
    EventOut,
    FileOut,
    MatchState,
    Progress,
    ResolveDuplicate,
    Role,
    UploadIn,
    UploadLink,
)
from app.storage import FileMissing, Storage, StorageError

router = APIRouter(prefix="/documents", tags=["documents"])

UPLOADS_PER_HOUR = 60


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _unavailable() -> ApiError:
    return ApiError(503, "storage_unavailable", "File storage didn't answer. Try again.")


def _upload_path(caller: OrgCaller, upload_id: UUID) -> str:
    """Made from who is asking, so nobody can name a file that someone else uploaded."""
    return f"{caller.org_id}/{caller.user.id}/{upload_id}"


def _documents(caller: OrgCaller) -> DocumentRepository:
    return DocumentRepository(caller.session, caller.org_id, caller.sees_only)


def _check_hourly_limit(caller: OrgCaller) -> None:
    if _documents(caller).added_in_last_hour(caller.user.id) >= UPLOADS_PER_HOUR:
        raise ApiError(
            429,
            "too_many_uploads",
            f"You can add {UPLOADS_PER_HOUR} receipts an hour. Try again a little later.",
        )


def _unsure(checks: dict[str, Any] | None) -> list[Any]:
    """Fields with a doubt that no person has settled."""
    return [
        name
        for name in FIELDS
        if checks and checks[name]["doubts"] and not checks[name]["by_person"]
    ]


def _suspected(document: Document) -> bool:
    return document.status in OPEN and ReceiptBook.suspected_duplicate(document)


def _row(found: InboxRow, caller: OrgCaller) -> dict[str, Any]:
    document = found.document
    match = MatchState(found.match_state) if found.match_state else None
    if caller.sees_only is not None and match is not MatchState.CONFIRMED:
        match = None
    total = (
        SignedMoney(amount_minor=found.total_minor, currency=Currency(found.currency))
        if found.currency is not None and found.total_minor is not None
        else None
    )
    return {
        "id": document.id,
        "file_name": document.file_name,
        "status": DocumentStatus(document.status),
        "created_at": document.created_at,
        "vendor_name": found.vendor_name,
        "total": total,
        "possible_duplicate": _suspected(document),
        "unsure": _unsure(found.checks) if document.status in OPEN else [],
        "match": match,
    }


def _events(events: list[DocumentEvent]) -> list[EventOut]:
    return [
        EventOut(
            step=event.step,
            message=event.message,
            duration_ms=event.duration_ms,
            created_at=event.created_at,
        )
        for event in events
    ]


def document_out(caller: OrgCaller, document_id: UUID) -> DocumentOut:
    documents = _documents(caller)
    found = documents.opened(document_id)
    progress = documents.progress(document_id)
    if found is None or progress is None:
        raise not_found("receipt")
    document, receipt, reading = found.document, found.receipt, found.reading
    bank = receipt_match(caller, receipt, document) if receipt and document.status in OPEN else None
    approval = Approvals(caller).approval_out(document, receipt) if receipt else None
    row = InboxRow(
        document,
        found.vendor_name,
        receipt.currency if receipt else None,
        receipt.total_minor if receipt else None,
        reading.confidence.get("fields") if receipt and reading else None,
        bank.match.state.value if bank and bank.match else None,
    )
    duplicate = None
    if document.duplicate_of and document.duplicate_reason:
        original = documents.row(document.duplicate_of)
        duplicate = DuplicateOut(
            reason=DuplicateReason(document.duplicate_reason),
            original=DocumentRow(**_row(original, caller)) if original else None,
        )
    return DocumentOut(
        **_row(row, caller),
        failure_reason=document.failure_reason,
        events=_events(progress[1]),
        **_wait(caller, document),
        added_by=found.added_by or "Someone",
        project_name=found.project_name,
        duplicate=duplicate,
        receipt=receipt_out(caller, found),
        bank=bank,
        approval=approval,
    )


@router.get("")
def list_documents(
    caller: OrgCallerDep,
    done: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> DocumentPage:
    documents = _documents(caller)
    rows, next_cursor = documents.inbox(done=done, limit=limit, cursor=cursor)
    return DocumentPage(
        items=[DocumentRow(**_row(row, caller)) for row in rows],
        next_cursor=next_cursor,
        waiting=documents.waiting(),
    )


@router.post("/upload-url")
def create_upload_url(body: UploadIn, caller: OrgCallerDep, request: Request) -> UploadLink:
    """A link that accepts one file, so the file goes straight to storage."""
    if body.size_bytes > MAX_BYTES:
        raise ApiError(
            422, "too_large", "This file is larger than 10 MB. Use a smaller copy.", "size_bytes"
        )
    _check_hourly_limit(caller)
    upload_id = uuid4()
    try:
        url = _storage(request).upload_link(_upload_path(caller, upload_id))
    except StorageError:
        raise _unavailable() from None
    return UploadLink(upload_id=upload_id, url=url)


@router.post("", status_code=201)
def create_document(
    body: DocumentIn,
    caller: OrgCallerDep,
    request: Request,
    response: Response,
    later: BackgroundTasks,
) -> DocumentAdded:
    """Check what was really uploaded, then start reading it.

    Repeating this with the same upload_id gives the same answer, so it needs no Idempotency-Key.
    """
    storage, path = _storage(request), _upload_path(caller, body.upload_id)
    try:
        content = storage.download(path)
    except FileMissing:
        raise ApiError(
            422, "not_uploaded", "The file didn't arrive. Try again.", "upload_id"
        ) from None
    except StorageError:
        raise _unavailable() from None
    sha256 = hashlib.sha256(content).hexdigest()
    demo = sample.school_upload(body.file_name, body.kind, sha256) if caller.is_sample else None
    try:
        facts = inspect(content if demo is None else demo)
    except UnusableFile as problem:
        storage.delete([path])
        raise ApiError(422, problem.code, problem.message) from None

    if body.kind == "payment":
        if caller.role is not Role.OWNER:
            raise ApiError(403, "forbidden", "Only an owner can add a client's payment.")
        if body.project_id is None:
            raise ApiError(422, "unknown_project", "Choose the project.", "project_id")
    projects = ProjectNameRepository(caller.session, caller.org_id)
    if body.project_id is not None and projects.name(body.project_id, active_only=True) is None:
        raise ApiError(422, "unknown_project", "Choose one of the projects.", "project_id")

    lock(caller.session, "document", caller.org_id, sha256)
    existing = _documents(caller).by_sha256(sha256)
    if existing is not None:
        if existing.storage_path != path:
            storage.delete([path])
            response.status_code = 200
        seen = _documents(caller).row(existing.id)
        return DocumentAdded(
            result="added" if existing.storage_path == path else "already_added",
            document=DocumentRow(**_row(seen, caller)) if seen else None,
        )

    _check_hourly_limit(caller)
    document = _documents(caller).add(
        Document(
            storage_path=path,
            sha256=sha256,
            source=sample.SOURCE if demo is not None else "upload",
            uploaded_by=caller.user.id,
            status="uploaded",
            file_name=mask_card_numbers(body.file_name)[:200],
            content_type=facts.content_type,
            size_bytes=len(content),
            page_count=facts.page_count,
            project_id=body.project_id,
            kind=body.kind,
        )
    )
    _record(caller, "document.added", document)
    if body.kind == "payment" and body.project_id is not None:
        add_proof(caller, document, body.project_id)
    _again(caller, request, later, document, attempt=1, demo=demo)
    row = _documents(caller).row(document.id) if demo is not None else None
    return DocumentAdded(
        result="added",
        document=DocumentRow(**_row(row or InboxRow(document, None, None, None, None), caller)),
    )


@router.get("/{document_id}")
def get_document(document_id: UUID, caller: OrgCallerDep) -> DocumentOut:
    return document_out(caller, document_id)


@router.get("/{document_id}/events")
def get_document_events(document_id: UUID, caller: OrgCallerDep) -> Progress:
    found = _documents(caller).progress(document_id)
    if found is None:
        raise not_found("receipt")
    document, events = found
    return Progress(
        status=DocumentStatus(document.status),
        failure_reason=document.failure_reason,
        events=_events(events),
        **_wait(caller, document),
    )


def _wait(caller: OrgCaller, document: Document) -> dict[str, bool]:
    wait = waiting(caller.session, document)
    return {"slow": wait.slow(document.status), "reader_running": wait.reader_running}


@router.get("/{document_id}/file")
def get_document_file(document_id: UUID, caller: OrgCallerDep, request: Request) -> FileOut:
    document = _documents(caller).get(document_id)
    if document is None:
        raise not_found("receipt")
    path = document.storage_path
    paths = [path]
    if document.content_type == PDF and document.image_hash is not None:
        # The worker saves a picture of each page before it sets image_hash.
        paths += [page_path(path, number) for number in range(1, document.page_count + 1)]
    try:
        original, *pages = _storage(request).view_links(paths)
    except FileMissing:
        raise not_found("file") from None
    except StorageError:
        raise _unavailable() from None
    return FileOut(original=original, pages=pages if document.content_type == PDF else [original])


@router.post("/{document_id}/retry")
def retry_document(
    document_id: UUID, caller: OrgCallerDep, request: Request, later: BackgroundTasks
) -> DocumentOut:
    """Read a document again from the start, after it failed, was put away, or waited too long.

    A sample receipt is read again from its recorded answers, never by a model.
    """
    if caller.is_sample:
        # Match readers' lock order before a prepared reading runs in this transaction.
        ReceiptBook(caller.session, caller.org_id, caller.user.id).take_turns()
    document = _for_update(caller, document_id)
    if document.status in BEING_READ:
        wait = waiting(caller.session, document)
        if not wait.slow(document.status):
            raise ApiError(409, "not_slow", "This receipt is still in the queue. Give it a moment.")
        if wait.queued:
            return document_out(caller, document.id)
    elif document.status not in ("failed", "rejected"):
        raise ApiError(409, "not_failed", "This receipt isn't waiting for another try.")
    before = audit.snapshot(document)
    document.status, document.failure_reason = "uploaded", None
    caller.session.flush()
    _record(caller, "document.retried", document, before)
    attempt = EventRepository(caller.session, caller.org_id).latest_attempt(document.id) + 1
    demo = (
        sample.school_upload(document.file_name, document.kind, document.sha256)
        if caller.is_sample
        else None
    )
    _again(caller, request, later, document, attempt, demo=demo)
    return document_out(caller, document.id)


def _again(
    caller: OrgCaller,
    request: Request,
    later: BackgroundTasks,
    document: Document,
    attempt: int,
    *,
    demo: bytes | None,
) -> None:
    if demo is not None:
        document.source = sample.SOURCE
        work = sample.recorded_work(
            request.app.state.sessions, _storage(request), document.file_name
        )
        reader = ReadDocument(
            work, caller.org_id, document.id, attempt, setup_session=caller.session
        )
        reader.run(content=demo)
        return
    if document.source != sample.SOURCE:
        _start(caller, request, document, attempt=attempt)
        return
    # After the commit, so the reading sees the document as this request left it.
    later.add_task(
        sample.read_one,
        request.app.state.sessions,
        _storage(request),
        caller.org_id,
        document.id,
        document.file_name,
        attempt,
    )


@router.post("/{document_id}/reject")
def reject_document(document_id: UUID, caller: OrgCallerDep) -> DocumentOut:
    """Put away a file that could not be read, or one that isn't a receipt ("Not a receipt").
    Only before it is saved. Nothing is deleted, and its bank payment is free again."""
    book = ReceiptBook(caller.session, caller.org_id, caller.user.id)
    book.take_turns()
    document = _for_update(caller, document_id)
    if document.status != "failed" and document.status not in OPEN:
        raise ApiError(409, "not_failed", "Only a file that isn't saved yet can be put away.")
    before = audit.snapshot(document)
    receipt = book.receipts.of_document(document.id)
    bank = bank_of(caller) if receipt is not None else None
    document.status = "rejected"
    caller.session.flush()
    if bank is not None and receipt is not None:
        bank.release(receipt.id)
    _record(caller, "document.rejected", document, before)
    if bank is not None:
        bank.run_matching()
    return document_out(caller, document.id)


@router.post("/{document_id}/read-again")
def read_again(document_id: UUID, caller: OrgCallerDep, request: Request) -> DocumentOut:
    """Read an unsaved receipt once more, with the stronger model only. Once per receipt, never
    after a person changed it, and within the company's monthly AI limit like any reading."""
    book = ReceiptBook(caller.session, caller.org_id, caller.user.id)
    book.take_turns()
    document = _for_update(caller, document_id)
    why = book.why_not_read_again(document)
    if why is not None:
        raise ApiError(409, "cannot_read_again", why)
    receipt = book.receipts.of_document(document.id)
    before = audit.snapshot(document)
    if receipt is not None:
        bank_of(caller).release(receipt.id)
    document.status, document.failure_reason = "uploaded", None
    caller.session.flush()
    _record(caller, READ_AGAIN, document, before)
    attempt = EventRepository(caller.session, caller.org_id).latest_attempt(document.id) + 1
    request.app.state.reading.add(
        caller.session,
        org_id=caller.org_id,
        document_id=document.id,
        attempt=attempt,
        strong=True,
    )
    return document_out(caller, document.id)


@router.post("/{document_id}/resolve-duplicate")
def resolve_duplicate(
    document_id: UUID, body: ResolveDuplicate, caller: OrgCallerDep
) -> DocumentOut:
    """A person decides. Keeping also brings back one that was removed by mistake."""
    book = ReceiptBook(caller.session, caller.org_id, caller.user.id)
    book.take_turns()
    document = _for_update(caller, document_id)
    receipt = book.receipts.of_document(document.id)
    removed = document.status == "duplicate"
    if receipt is None or not (_suspected(document) or (removed and body.action == "keep")):
        raise ApiError(409, "not_a_duplicate", "This receipt isn't marked as a duplicate.")
    before = audit.snapshot(document)
    bank = bank_of(caller)
    if body.action == "remove":
        document.status = "duplicate"
        caller.session.flush()
        bank.release(receipt.id)
    else:
        document.duplicate_reason = DuplicateReason.KEPT
        book.settle(document, receipt, book.current(receipt)[0])
    _record(caller, f"document.duplicate_{body.action}", document, before)
    bank.run_matching()
    return document_out(caller, document.id)


def _for_update(caller: OrgCaller, document_id: UUID) -> Document:
    document = _documents(caller).get_for_update(document_id)
    if document is None:
        raise not_found("receipt")
    return document


def _record(
    caller: OrgCaller, action: str, document: Document, before: dict[str, Any] | None = None
) -> None:
    audit.record(
        caller.session,
        org_id=caller.org_id,
        actor_id=caller.user.id,
        action=action,
        entity_id=document.id,
        before=before,
        after=audit.snapshot(document),
    )


def _start(caller: OrgCaller, request: Request, document: Document, attempt: int) -> None:
    request.app.state.reading.add(
        caller.session, org_id=caller.org_id, document_id=document.id, attempt=attempt
    )
