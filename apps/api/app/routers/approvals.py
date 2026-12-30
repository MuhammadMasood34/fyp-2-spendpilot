"""Approvals between people and departments, and the departments themselves."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.approval_desk import ApprovalDesk, Attachment
from app.approval_schemas import (
    ApprovalsOut,
    ApproveIn,
    DepartmentHeadIn,
    DepartmentIn,
    DepartmentsOut,
    FileLink,
    ForwardIn,
    LinkChoices,
    PlaceIn,
    RejectIn,
    RequestIn,
    RequestOut,
)
from app.context import OrgCallerDep, OwnerDep
from app.domain.cards import mask_card_numbers
from app.errors import ApiError, not_found
from app.reading.prepare import UnusableFile, inspect
from app.routers.documents import _storage, _unavailable, _upload_path
from app.storage import FileMissing, StorageError

router = APIRouter(tags=["approvals"])


@router.get("/departments")
def list_departments(caller: OrgCallerDep) -> DepartmentsOut:
    """Department and people names, so anyone can choose where to send a request."""
    return ApprovalDesk(caller).departments_out()


@router.post("/departments", status_code=201)
def create_department(body: DepartmentIn, caller: OwnerDep) -> DepartmentsOut:
    return ApprovalDesk(caller).add_department(body.name)


@router.put("/members/{user_id}/department")
def place_member(user_id: UUID, body: PlaceIn, caller: OwnerDep) -> DepartmentsOut:
    return ApprovalDesk(caller).place(user_id, body.department_id)


@router.put("/departments/{department_id}/head")
def set_department_head(
    department_id: UUID, body: DepartmentHeadIn, caller: OwnerDep
) -> DepartmentsOut:
    return ApprovalDesk(caller).set_head(department_id, body.user_id)


@router.get("/approvals")
def list_approvals(caller: OrgCallerDep) -> ApprovalsOut:
    """Waiting for me (or my department), and sent by me."""
    return ApprovalDesk(caller).listed()


@router.get("/approval-links")
def approval_links(caller: OrgCallerDep) -> LinkChoices:
    """Receipts and invoices a request may point to. Only a reference."""
    return ApprovalDesk(caller).link_choices()


@router.post("/approvals", status_code=201)
def create_approval(body: RequestIn, caller: OrgCallerDep, request: Request) -> RequestOut:
    attachment = None
    if body.upload_id is not None:
        storage, path = _storage(request), _upload_path(caller, body.upload_id)
        try:
            content = storage.download(path)
        except FileMissing:
            raise ApiError(
                422, "not_uploaded", "The file didn't arrive. Try again.", "upload_id"
            ) from None
        except StorageError:
            raise _unavailable() from None
        try:
            facts = inspect(content)  # An image or a PDF. Its text is never read.
        except UnusableFile as problem:
            storage.delete([path])
            raise ApiError(422, problem.code, problem.message, "upload_id") from None
        name = mask_card_numbers(body.file_name or "File")[:200] or "File"
        attachment = Attachment(path=path, name=name, content_type=facts.content_type)
    return ApprovalDesk(caller).create(body, attachment)


@router.get("/approvals/{request_id}")
def get_approval(request_id: UUID, caller: OrgCallerDep) -> RequestOut:
    return ApprovalDesk(caller).one(request_id)


@router.get("/approvals/{request_id}/file")
def get_approval_file(request_id: UUID, caller: OrgCallerDep, request: Request) -> FileLink:
    return _file(request, ApprovalDesk(caller).file_path(request_id))


@router.get("/approvals/{request_id}/receipt-file")
def get_approval_receipt_file(request_id: UUID, caller: OrgCallerDep, request: Request) -> FileLink:
    return _file(request, ApprovalDesk(caller).receipt_file_path(request_id))


def _file(request: Request, path: str) -> FileLink:
    try:
        (url,) = _storage(request).view_links([path])
    except FileMissing:
        raise not_found("file") from None
    except StorageError:
        raise _unavailable() from None
    return FileLink(url=url)


@router.post("/approvals/{request_id}/approve")
def approve(request_id: UUID, body: ApproveIn, caller: OrgCallerDep) -> RequestOut:
    return ApprovalDesk(caller).approve(request_id, body)


@router.post("/approvals/{request_id}/forward")
def forward(request_id: UUID, body: ForwardIn, caller: OrgCallerDep) -> RequestOut:
    return ApprovalDesk(caller).forward(request_id, body)


@router.post("/approvals/{request_id}/reject")
def reject(request_id: UUID, body: RejectIn, caller: OrgCallerDep) -> RequestOut:
    return ApprovalDesk(caller).reject(request_id, body)
