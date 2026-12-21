"""Export my data: two spreadsheets. The history has its own download on the Team screen."""

from fastapi import APIRouter, Response

from app.context import OrgCaller, OrgCallerDep, OwnerDep
from app.domain.dates import today_in
from app.export import bank_sheet, receipts_sheet
from app.repositories.tenant import database_now
from app.simple import Simple

router = APIRouter(prefix="/export", tags=["export"])


def _file(caller: OrgCaller, name: str, content: str) -> Response:
    today = today_in(caller.timezone, database_now(caller.session))
    name = f"SpendPilot {name} {today.isoformat()}.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get(
    "/receipts.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_receipts(caller: OrgCallerDep) -> Response:
    """Receipts and what each project paid. A member gets only their own."""
    return _file(caller, "receipts", receipts_sheet(Simple(caller)))


@router.get(
    "/bank.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_bank_payments(caller: OwnerDep) -> Response:
    """Every bank payment, and what it is."""
    return _file(caller, "bank payments", bank_sheet(Simple(caller)))
