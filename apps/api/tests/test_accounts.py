"""Renaming an account and saying whose card it is."""

from typing import Any

import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.teller import open_account
from tests.test_reading import rows


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "USD")


def account_of(boss: Person, account_id: str) -> Any:
    (found,) = [item for item in boss.get("/v1/accounts").json() if item["id"] == account_id]
    return found


def test_an_account_can_be_renamed_and_card_numbers_never_stay(boss: Person, urls: Urls) -> None:
    account = open_account(boss)
    renamed = boss.patch(f"/v1/accounts/{account}", {"version": 1, "name": "Meezan card"})
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["version"]) == ("Meezan card", 2)
    masked = boss.patch(
        f"/v1/accounts/{account}", {"version": 2, "name": "Card 4111 1111 1111 1111"}
    )
    assert "4111 1111 1111 1111" not in masked.json()["name"]
    assert masked.json()["name"].endswith("1111")
    stale = boss.patch(f"/v1/accounts/{account}", {"version": 1, "name": "Old"})
    assert stale.status_code == 409
    assert account_of(boss, account)["version"] == 3
    assert rows(
        urls,
        "select count(*) from audit_events where entity_id = %s and action = 'account.updated'",
        account,
    ) == [(2,)]


def test_the_card_holder_is_someone_in_the_organization(
    boss: Person, member_of: Any, person: MakePerson
) -> None:
    account = open_account(boss)
    member = member_of(boss)
    holders = boss.get("/v1/accounts/holders").json()
    assert len(holders) == 2
    member_id = next(item["id"] for item in holders if item["id"] != _my_id(boss))
    given = boss.patch(f"/v1/accounts/{account}", {"version": 1, "holder_user_id": member_id})
    assert given.status_code == 200, given.text
    assert account_of(boss, account)["holder_user_id"] == member_id

    stranger = person()
    stranger_id = stranger.get("/v1/me").json()["id"]
    refused = boss.patch(f"/v1/accounts/{account}", {"version": 2, "holder_user_id": stranger_id})
    assert refused.status_code == 422
    assert refused.json()["code"] == "unknown_person"

    cleared = boss.patch(f"/v1/accounts/{account}", {"version": 2, "holder_user_id": None})
    assert cleared.json()["holder_user_id"] is None
    assert member.patch(f"/v1/accounts/{account}", {"version": 3, "name": "x"}).status_code == 403
    assert member.get("/v1/accounts/holders").status_code == 403


def _my_id(person: Person) -> str:
    me: str = person.get("/v1/me").json()["id"]
    return me


def test_another_organizations_account_cannot_be_changed(boss: Person, owner: MakePerson) -> None:
    theirs = open_account(owner("Other Books", "USD"))
    tried = boss.patch(f"/v1/accounts/{theirs}", {"version": 1, "name": "Mine now"})
    made_up = boss.patch(
        "/v1/accounts/00000000-0000-4000-8000-000000000000", {"version": 1, "name": "x"}
    )
    assert tried.status_code == made_up.status_code == 404
    assert tried.json() == made_up.json()
