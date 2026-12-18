"""Approves receipts and splits charges the way an owner does."""

from typing import Any

from tests.conftest import Person


def make_project(
    boss: Person,
    name: str,
    *,
    client: str | None = "Harbor Clinics",
    headcount: int | None = None,
    billing: str = "billable",
) -> Any:
    client_id = None
    if client is not None:
        found = [item for item in boss.get("/v1/clients").json()["items"] if item["name"] == client]
        client_id = (
            found[0]["id"] if found else boss.post("/v1/clients", {"name": client}).json()["id"]
        )
    body: dict[str, Any] = {"name": name, "client_id": client_id, "billing": billing}
    if headcount is not None:
        body["headcount"] = headcount
    made = boss.post("/v1/projects", body)
    assert made.status_code == 201, made.text
    return made.json()


def shares(*parts: tuple[str, int]) -> dict[str, Any]:
    """A percentage split: (project id, basis points)."""
    return {
        "method": "percentage",
        "parts": [{"project_id": project, "share_bp": share} for project, share in parts],
    }


def approve(
    boss: Person,
    opened: Any,
    split: dict[str, Any] | None,
    *,
    always: bool = False,
    charge_id: str | None = None,
) -> Any:
    receipt = opened["receipt"]
    body: dict[str, Any] = {
        "version": receipt["version"],
        "charge_id": charge_id or opened["bank"]["match"]["charge"]["id"],
        "always": always,
    }
    if split is not None:
        body["split"] = split
    return boss.post(f"/v1/receipts/{receipt['id']}/approve", body)


def split_charge(boss: Person, charge_id: str, split: dict[str, Any]) -> Any:
    panel = boss.get(f"/v1/charges/{charge_id}/split").json()
    based_on = panel["current"]["version"] if panel["current"] else None
    return boss.request(
        "PUT", f"/v1/charges/{charge_id}/split", json={"based_on": based_on, "split": split}
    )


def statement_for(boss: Person, project_id: str, period: str) -> Any:
    made = boss.post(f"/v1/projects/{project_id}/statements", {"period": period})
    assert made.status_code in (200, 201), made.text
    return made.json()


def issue(boss: Person, statement: Any) -> Any:
    return boss.post(
        f"/v1/statements/{statement['id']}/issue",
        {"version": statement["version"], "markup_bp": statement["markup_bp"]},
    )
