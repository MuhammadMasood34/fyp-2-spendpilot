from fastapi import APIRouter, Request

from app.context import OrgCallerDep
from app.domain.mail import company_address
from app.simple_schemas import EmailAddressOut

router = APIRouter(tags=["mail"])


@router.get("/email-address")
def get_email_address(caller: OrgCallerDep, request: Request) -> EmailAddressOut:
    """Where this company's people can send receipts. Empty when receipts by email are off."""
    inbox = request.app.state.mail_address
    return EmailAddressOut(address=company_address(inbox, caller.org_id) if inbox else None)
