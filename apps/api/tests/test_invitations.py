from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls, invite


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner()


def accept(someone: Person, token: str) -> object:
    return someone.post("/v1/invitations/accept", {"token": token})


def test_an_invited_person_joins_with_the_role_given(boss: Person, person: MakePerson) -> None:
    guest = person()
    made = invite(boss, guest.email.upper(), "member")
    assert made["email"] == guest.email
    assert made["state"] == "pending"

    preview = guest.post("/v1/invitations/preview", {"token": made["token"]})
    assert preview.json() == {"organization_name": "Northstar Labs", "role": "member"}
    joined = guest.post("/v1/invitations/accept", {"token": made["token"]})
    assert joined.status_code == 200
    assert joined.json()["id"] == str(boss.org_id)
    assert joined.json()["role"] == "member"
    assert [row["state"] for row in boss.get("/v1/invitations").json()["items"]] == ["accepted"]


def test_only_the_hash_is_stored(boss: Person, urls: Urls) -> None:
    key = {"Idempotency-Key": "once"}
    body = {"email": "new@example.com", "role": "member"}
    token = boss.post("/v1/invitations", body, headers=key).json()["token"]
    with psycopg.connect(urls.admin) as connection:
        for table in ("invitations", "idempotency_keys", "audit_events"):
            rows = connection.execute(f"select t::text from {table} t".encode()).fetchall()
            assert token not in str(rows), table
    replay = boss.post("/v1/invitations", body, headers=key)
    assert replay.status_code == 201
    assert replay.json()["token"] is None
    assert "token" not in boss.get("/v1/invitations").json()["items"][0]


def test_a_link_works_once(boss: Person, person: MakePerson, urls: Urls) -> None:
    guest = person()
    token = invite(boss, guest.email)["token"]
    assert guest.post("/v1/invitations/accept", {"token": token}).status_code == 200
    # A double click is harmless.
    assert guest.post("/v1/invitations/accept", {"token": token}).status_code == 200
    assert len(guest.get("/v1/me").json()["organizations"]) == 1
    # But the link cannot bring someone back after they are removed.
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "delete from memberships where user_id = (select id from users where email = %s)",
            [guest.email],
        )
    again = guest.post("/v1/invitations/accept", {"token": token})
    assert again.status_code == 410
    assert again.json()["code"] == "invitation_accepted"


def test_two_clicks_at_the_same_moment_join_once(boss: Person, person: MakePerson) -> None:
    guest = person()
    token = invite(boss, guest.email)["token"]
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(
                lambda _: guest.post("/v1/invitations/accept", {"token": token}).status_code,
                range(4),
            )
        )
    assert codes == [200] * 4
    assert len(guest.get("/v1/me").json()["organizations"]) == 1


def test_a_revoked_link_stops_working(boss: Person, person: MakePerson) -> None:
    guest = person()
    made = invite(boss, guest.email)
    path = f"/v1/invitations/{made['id']}/revoke"
    assert boss.post(path).json()["state"] == "revoked"
    assert boss.post(path).status_code == 200
    for step in ("preview", "accept"):
        response = guest.post(f"/v1/invitations/{step}", {"token": made["token"]})
        assert response.status_code == 410
        assert response.json()["code"] == "invitation_revoked"
    # The address can be invited again.
    invite(boss, guest.email)


def test_an_expired_link_stops_working(boss: Person, person: MakePerson, urls: Urls) -> None:
    guest = person()
    made = invite(boss, guest.email)
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "update invitations set expires_at = now() - interval '1 second' where id = %s",
            [made["id"]],
        )
    response = guest.post("/v1/invitations/accept", {"token": made["token"]})
    assert response.status_code == 410
    assert response.json()["code"] == "invitation_expired"
    assert boss.get("/v1/invitations").json()["items"][0]["state"] == "expired"
    invite(boss, guest.email)


def test_it_works_only_for_the_invited_address(boss: Person, person: MakePerson) -> None:
    token = invite(boss, "someone.else@example.com")["token"]
    stranger = person()
    response = stranger.post("/v1/invitations/accept", {"token": token})
    assert response.status_code == 403
    assert "someone.else" not in response.text
    assert "Northstar" not in response.text
    assert stranger.get("/v1/me").json()["organizations"] == []


def test_a_made_up_link_is_refused(person: MakePerson) -> None:
    response = person().post("/v1/invitations/accept", {"token": "x" * 43})
    assert response.status_code == 404


def test_the_same_person_is_not_invited_twice(boss: Person, person: MakePerson) -> None:
    guest = person()
    token = invite(boss, guest.email)["token"]
    twice = boss.post("/v1/invitations", {"email": guest.email, "role": "member"})
    assert twice.json()["code"] == "already_invited"
    accept(guest, token)
    member = boss.post("/v1/invitations", {"email": guest.email, "role": "member"})
    assert member.status_code == 409
    assert member.json()["code"] == "already_member"


def test_accepted_invitations_cannot_be_revoked(boss: Person, person: MakePerson) -> None:
    guest = person()
    made = invite(boss, guest.email)
    accept(guest, made["token"])
    assert boss.post(f"/v1/invitations/{made['id']}/revoke").status_code == 409


@pytest.mark.parametrize("role", ["finance", "project_lead", "admin"])
def test_roles_that_are_not_built_cannot_be_given(boss: Person, role: str) -> None:
    response = boss.post("/v1/invitations", {"email": "x@example.com", "role": role})
    assert response.status_code == 422


@pytest.mark.parametrize("email", ["", "sana", "sana@", "@example.com", "a b@example.com"])
def test_bad_addresses_are_refused(boss: Person, email: str) -> None:
    response = boss.post("/v1/invitations", {"email": email, "role": "member"})
    assert response.status_code == 422
    assert response.json()["field"] == "email"
