import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import DictRow, dict_row
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.conftest import MakePerson, Person, Urls, invite

type Database = psycopg.Connection[DictRow]


@pytest.fixture
def database(urls: Urls) -> Iterator[Database]:
    with psycopg.connect(urls.admin, row_factory=dict_row) as connection:
        yield connection


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner()


def usd(amount: int) -> dict[str, Any]:
    return {"amount_minor": amount, "currency": "USD"}


def client(boss: Person, name: str = "Harbor Clinics") -> str:
    response = boss.post("/v1/clients", {"name": name})
    assert response.status_code == 201
    return str(response.json()["id"])


def events(database: Database, boss: Person) -> list[DictRow]:
    return database.execute(
        "select action, entity_id::text, before, after, actor_id is not null as has_actor "
        "from audit_events where org_id = %s order by created_at, id",
        [boss.org_id],
    ).fetchall()


def test_creating_an_organization_makes_you_its_owner(boss: Person, database: Database) -> None:
    organizations = boss.get("/v1/me").json()["organizations"]
    assert organizations == [
        {
            "id": str(boss.org_id),
            "name": "Northstar Labs",
            "base_currency": "USD",
            "timezone": "Asia/Karachi",
            "role": "owner",
            "is_sample": False,
        }
    ]
    assert [event["action"] for event in events(database, boss)] == ["organization.created"]


def test_a_project_round_trip(boss: Person) -> None:
    sent = {
        "name": "  Patient portal ",
        "client_id": client(boss),
        "budget": usd(120_000),
        "monthly_fee": usd(950_000),
        "headcount": 4,
    }
    made = boss.post("/v1/projects", sent)
    assert made.status_code == 201
    assert made.json() == {
        **sent,
        "id": made.json()["id"],
        "name": "Patient portal",
        "client_name": "Harbor Clinics",
        "color_slot": 1,
        "archived_at": None,
        "version": 1,
        "billing": "billable",
        "spent_this_month": usd(0),
    }
    assert boss.get(f"/v1/projects/{made.json()['id']}").json() == made.json()
    assert boss.get("/v1/projects").json() == {"items": [made.json()], "next_cursor": None}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({}, "name"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 121}, "name"),
        ({"name": "x", "budget": {"amount_minor": 12.5, "currency": "USD"}}, "budget.amount_minor"),
        ({"name": "x", "budget": {"amount_minor": -1, "currency": "USD"}}, "budget.amount_minor"),
        ({"name": "x", "budget": {"amount_minor": 1, "currency": "PKR"}}, "budget"),
        ({"name": "x", "headcount": 2.5}, "headcount"),
        ({"name": "x", "billing": "internal"}, "billing"),
        ({"name": "x", "org_id": str(uuid4())}, "org_id"),
    ],
)
def test_bad_projects_are_refused_with_the_field_named(
    boss: Person, body: dict[str, Any], field: str
) -> None:
    response = boss.post("/v1/projects", body)
    assert response.status_code == 422
    assert response.json()["field"] == field
    assert boss.get("/v1/projects").json()["items"] == []


def test_colors_go_to_three_client_projects_and_come_back(boss: Person) -> None:
    client_id = client(boss)

    def add(name: str, **more: Any) -> dict[str, Any]:
        made: dict[str, Any] = boss.post("/v1/projects", {"name": name, **more}).json()
        return made

    assert add("Internal")["color_slot"] is None
    first = add("One", client_id=client_id)
    others = [add(name, client_id=client_id) for name in ("Two", "Three", "Four")]
    assert [first["color_slot"], *[item["color_slot"] for item in others]] == [1, 2, 3, None]

    archived = boss.patch(f"/v1/projects/{first['id']}", {"version": 1, "archived": True}).json()
    assert archived["color_slot"] is None
    assert archived["archived_at"] is not None
    assert add("Five", client_id=client_id)["color_slot"] == 1
    restored = boss.patch(f"/v1/projects/{first['id']}", {"version": 2, "archived": False}).json()
    assert restored["archived_at"] is None
    assert restored["color_slot"] is None


def colored(boss: Person, *names: str) -> dict[str, dict[str, Any]]:
    """Client projects added in this order, by name."""
    client_id = client(boss)
    return {
        name: boss.post("/v1/projects", {"name": name, "client_id": client_id}).json()
        for name in names
    }


def set_archived(boss: Person, project: dict[str, Any], archived: bool) -> dict[str, Any]:
    response = boss.patch(
        f"/v1/projects/{project['id']}", {"version": project["version"], "archived": archived}
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def test_archiving_a_project_frees_its_color_for_the_next_one(boss: Person) -> None:
    made = colored(boss, "One", "Two", "Three")
    assert made["Two"]["color_slot"] == 2
    assert set_archived(boss, made["Two"], True)["color_slot"] is None
    assert colored(boss, "Next")["Next"]["color_slot"] == 2


def test_undoing_an_archive_works_when_the_color_was_taken(boss: Person) -> None:
    made = colored(boss, "One", "Two", "Three")
    archived = set_archived(boss, made["Two"], True)
    colored(boss, "Taker")
    restored = set_archived(boss, archived, False)
    assert restored["archived_at"] is None
    assert restored["color_slot"] is None
    slots = {row["name"]: row["color_slot"] for row in boss.get("/v1/projects").json()["items"]}
    assert slots == {"One": 1, "Two": None, "Three": 3, "Taker": 2}


def test_undoing_an_archive_gives_the_color_back_when_it_is_free(boss: Person) -> None:
    made = colored(boss, "One", "Two", "Three")
    archived = set_archived(boss, made["Two"], True)
    assert set_archived(boss, archived, False)["color_slot"] == 2


def test_any_number_of_projects_can_be_gray(boss: Person, database: Database) -> None:
    made = colored(boss, *[f"P{number}" for number in range(7)])
    assert [row["color_slot"] for row in made.values()] == [1, 2, 3, None, None, None, None]
    # The database rule itself: gray repeats freely, a color does not.
    database.execute(
        "insert into projects (org_id, name) values (%(org)s, 'a'), (%(org)s, 'b')",
        {"org": boss.org_id},
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        database.execute(
            "insert into projects (org_id, name, color_slot) values (%s, 'c', 1)", [boss.org_id]
        )
    database.rollback()


def test_archived_projects_are_listed_separately(boss: Person) -> None:
    made = boss.post("/v1/projects", {"name": "Old"}).json()
    boss.patch(f"/v1/projects/{made['id']}", {"version": 1, "archived": True})
    assert boss.get("/v1/projects").json()["items"] == []
    names = [row["name"] for row in boss.get("/v1/projects?archived=true").json()["items"]]
    assert names == ["Old"]


def test_a_stale_edit_is_refused(boss: Person) -> None:
    made = boss.post("/v1/projects", {"name": "First"}).json()
    path = f"/v1/projects/{made['id']}"
    edited = boss.patch(path, {"version": 1, "name": "Second"})
    assert edited.json()["version"] == 2
    stale = boss.patch(path, {"version": 1, "name": "Third"})
    assert stale.status_code == 409
    assert stale.json()["code"] == "stale_version"
    assert boss.get(path).json()["name"] == "Second"


def test_only_sent_fields_change_and_null_clears(boss: Person) -> None:
    made = boss.post(
        "/v1/projects", {"name": "P", "client_id": client(boss), "budget": usd(5), "headcount": 3}
    ).json()
    path = f"/v1/projects/{made['id']}"
    after = boss.patch(path, {"version": 1, "budget": None, "client_id": None}).json()
    assert (after["budget"], after["client_id"], after["color_slot"]) == (None, None, None)
    assert (after["name"], after["headcount"], after["version"]) == ("P", 3, 2)
    assert boss.patch(path, {"version": 2, "name": None}).status_code == 422


def test_saving_without_changes_does_nothing(boss: Person, database: Database) -> None:
    made = boss.post("/v1/projects", {"name": "Same"}).json()
    before = len(events(database, boss))
    again = boss.patch(f"/v1/projects/{made['id']}", {"version": 1, "name": "Same"})
    assert again.json()["version"] == 1
    database.rollback()
    assert len(events(database, boss)) == before


def test_editing_a_client(boss: Person) -> None:
    path = f"/v1/clients/{client(boss)}"
    edited = boss.patch(path, {"version": 1, "name": "Harbor", "default_markup_bp": 1000})
    assert edited.status_code == 200
    assert edited.json()["default_markup_bp"] == 1000
    assert boss.patch(path, {"version": 1, "name": "Late"}).status_code == 409
    assert boss.patch(path, {"version": 2, "name": None}).status_code == 422


def test_every_change_writes_an_audit_event(boss: Person, database: Database) -> None:
    client_id = client(boss)
    boss.patch(f"/v1/clients/{client_id}", {"version": 1, "name": "Harbor"})
    made = boss.post("/v1/projects", {"name": "Portal", "client_id": client_id}).json()
    path = f"/v1/projects/{made['id']}"
    boss.patch(path, {"version": 1, "budget": usd(700)})
    boss.patch(path, {"version": 2, "archived": True})
    boss.patch(path, {"version": 3, "archived": False})
    invitation = invite(boss, "new@example.com")
    boss.post(f"/v1/invitations/{invitation['id']}/revoke")

    trail = events(database, boss)
    assert [event["action"] for event in trail] == [
        "organization.created",
        "client.created",
        "client.updated",
        "project.created",
        "project.updated",
        "project.archived",
        "project.restored",
        "invitation.created",
        "invitation.revoked",
    ]
    assert all(event["has_actor"] for event in trail)
    updated = trail[4]
    assert updated["entity_id"] == made["id"]
    assert updated["before"]["budget_minor"] is None
    assert updated["after"]["budget_minor"] == 700
    assert trail[0]["before"] is None
    assert invitation["token"] not in str(trail)


def test_if_the_audit_event_fails_the_change_is_undone(
    boss: Person, api: TestClient, database: Database
) -> None:
    api_raises = cast(Any, api._transport).raise_server_exceptions
    cast(Any, api._transport).raise_server_exceptions = False
    try:
        with patch("app.audit.record", side_effect=RuntimeError("secret detail")):
            response = boss.post("/v1/projects", {"name": "Never saved"})
    finally:
        cast(Any, api._transport).raise_server_exceptions = api_raises
    assert response.status_code == 500
    assert "secret detail" not in response.text
    assert boss.get("/v1/projects").json()["items"] == []


def test_logs_say_where_an_error_happened_but_not_its_text(
    boss: Person, api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    cast(Any, api._transport).raise_server_exceptions = False
    try:
        with patch("app.audit.record", side_effect=RuntimeError("Key (email)=(sana@example.com)")):
            boss.post("/v1/projects", {"name": "Private name"})
        logging.getLogger("uvicorn.error").error("Exception in ASGI application\n")
    finally:
        cast(Any, api._transport).raise_server_exceptions = True
    assert "Unhandled RuntimeError in POST /projects" in caplog.text
    assert "projects.py" in caplog.text
    for private in ("sana@example.com", "Private name", "Exception in ASGI application"):
        assert private not in caplog.text


def test_if_the_commit_fails_nobody_is_told_it_worked(boss: Person, api: TestClient) -> None:
    """The transaction must end before the response is sent."""

    def fail(_: Session) -> None:
        raise RuntimeError

    cast(Any, api._transport).raise_server_exceptions = False
    event.listen(Session, "before_commit", fail)
    try:
        response = boss.post("/v1/projects", {"name": "Never saved"})
    finally:
        event.remove(Session, "before_commit", fail)
        cast(Any, api._transport).raise_server_exceptions = True
    assert response.status_code == 500
    assert boss.get("/v1/projects").json()["items"] == []


def test_pages_cover_everything_once(boss: Person) -> None:
    names = [f"P{number}" for number in range(7)]
    for name in names:
        boss.post("/v1/projects", {"name": name})
    seen: list[str] = []
    cursor: str | None = None
    while True:
        params = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = boss.get("/v1/projects", params=params).json()
        seen += [row["name"] for row in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == names


@pytest.mark.parametrize("cursor", ["rubbish", "!!!", "MjAyNi0wMS0wMXx4", "é"])
def test_a_bad_cursor_is_refused(boss: Person, cursor: str) -> None:
    response = boss.get("/v1/projects", params={"cursor": cursor})
    assert response.status_code == 422
    assert response.json()["field"] == "cursor"


# Idempotency


def test_repeating_a_request_makes_one_project(boss: Person) -> None:
    key = {"Idempotency-Key": "abc"}
    first = boss.post("/v1/projects", {"name": "Once"}, headers=key)
    again = boss.post("/v1/projects", {"name": "Once"}, headers=key)
    assert again.status_code == 201
    assert again.json() == first.json()
    assert again.headers["idempotent-replay"] == "true"
    assert len(boss.get("/v1/projects").json()["items"]) == 1


def test_the_same_key_with_another_body_or_endpoint_is_refused(boss: Person) -> None:
    key = {"Idempotency-Key": "abc"}
    boss.post("/v1/projects", {"name": "Once"}, headers=key)
    assert boss.post("/v1/projects", {"name": "Twice"}, headers=key).status_code == 409
    assert boss.post("/v1/clients", {"name": "Once"}, headers=key).status_code == 409


def test_a_key_belongs_to_one_organization(owner: MakePerson) -> None:
    key = {"Idempotency-Key": "shared"}
    made = [owner().post("/v1/projects", {"name": "Same"}, headers=key) for _ in range(2)]
    assert made[0].json()["id"] != made[1].json()["id"]


def test_creating_an_organization_twice_makes_one(person: MakePerson) -> None:
    someone = person()
    body = {"name": "Solo", "base_currency": "PKR", "timezone": "Asia/Karachi"}
    key = {"Idempotency-Key": "org"}
    made = [someone.post("/v1/organizations", body, headers=key).json()["id"] for _ in range(2)]
    assert made[0] == made[1]
    assert len(someone.get("/v1/me").json()["organizations"]) == 1


def test_repeats_at_the_same_moment_make_one(person: MakePerson) -> None:
    someone = person()
    someone.get("/v1/me")  # Adding the person would otherwise make the requests take turns.
    body = {"name": "Solo", "base_currency": "PKR", "timezone": "Asia/Karachi"}

    def send(_: int) -> str:
        made = someone.post("/v1/organizations", body, headers={"Idempotency-Key": "race"})
        assert made.status_code == 201, made.text
        return str(made.json()["id"])

    with ThreadPoolExecutor(4) as pool:
        assert len(set(pool.map(send, range(4)))) == 1
    assert len(someone.get("/v1/me").json()["organizations"]) == 1


def test_an_expired_key_can_be_used_again(boss: Person, database: Database) -> None:
    key = {"Idempotency-Key": "old"}
    first = boss.post("/v1/projects", {"name": "A"}, headers=key).json()
    database.execute(
        "update idempotency_keys set expires_at = now() - interval '1 minute' where org_id = %s",
        [boss.org_id],
    )
    database.commit()
    second = boss.post("/v1/projects", {"name": "B"}, headers=key)
    assert second.status_code == 201
    assert second.json()["id"] != first["id"]


def test_colors_stay_unique_when_projects_arrive_together(boss: Person) -> None:
    client_id = client(boss)

    def add(number: int) -> int | None:
        made = boss.post("/v1/projects", {"name": f"P{number}", "client_id": client_id})
        assert made.status_code == 201, made.text
        slot: int | None = made.json()["color_slot"]
        return slot

    with ThreadPoolExecutor(5) as pool:
        slots = list(pool.map(add, range(5)))
    assert sorted(slots, key=str) == [1, 2, 3, None, None]
