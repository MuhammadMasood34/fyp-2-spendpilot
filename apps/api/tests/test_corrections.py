"""A person corrects what was read: fields, vendors and duplicates."""

from typing import Any

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.desk import Desk

NOV, DEC = "06-pixelbench-nov.pdf", "07-pixelbench-dec.pdf"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


def audit(urls: Urls, person: Person, like: str = "receipt.%") -> list[Any]:
    with psycopg.connect(urls.admin) as connection:
        return connection.execute(
            "select action, entity_id::text, before, after, actor_id from audit_events "
            "where org_id = %s and action like %s order by created_at, id",
            [person.org_id, like],
        ).fetchall()


def usd(amount: int) -> dict[str, Any]:
    return {"amount_minor": amount, "currency": "USD"}


# Fields


def test_using_the_suggested_total_settles_it(boss: Person, desk: Desk, urls: Urls) -> None:
    def misread(form: dict[str, Any]) -> None:
        form["total"] = "$688.42"

    document = desk.add_and_read(boss, "01-cloudharbor-dec.pdf", change=misread)
    receipt = document["receipt"]
    body = {"version": receipt["version"], "total": receipt["suggested_total"]}
    fixed = boss.patch(f"/v1/receipts/{receipt['id']}", body)
    assert fixed.status_code == 200, fixed.text
    after = fixed.json()["receipt"]
    assert after["total"] == usd(63842)
    assert after["adds_up"] is True
    assert after["fields"]["total"]["by_person"] is True
    assert "total" not in fixed.json()["unsure"]
    action, entity, before, changed, actor = audit(urls, boss)[-1]
    assert (action, entity) == ("receipt.updated", receipt["id"])
    assert (before["total_minor"], changed["total_minor"]) == (68842, 63842)
    assert actor is not None
    stale = boss.patch(f"/v1/receipts/{receipt['id']}", body)
    assert stale.status_code == 409
    assert stale.json()["code"] == "stale_version"


def test_a_new_total_that_breaks_the_sums_says_so(boss: Person, desk: Desk) -> None:
    receipt = desk.add_and_read(boss, "01-cloudharbor-dec.pdf")["receipt"]
    path = f"/v1/receipts/{receipt['id']}"
    edited = boss.patch(path, {"version": 1, "total": usd(10000)}).json()
    assert edited["receipt"]["adds_up"] is False
    assert edited["receipt"]["suggested_total"] == usd(63842)
    lines = [{"text": "Everything", "amount": usd(10000)}]
    edited = boss.patch(path, {"version": 2, "lines": lines}).json()
    assert edited["receipt"]["adds_up"] is True
    assert edited["receipt"]["lines"] == lines


def test_lines_keep_their_order(boss: Person, desk: Desk) -> None:
    receipt = desk.add_and_read(boss, "01-cloudharbor-dec.pdf")["receipt"]
    lines = [{"text": f"Line {n}", "amount": usd(n)} for n in range(40)]
    path = f"/v1/receipts/{receipt['id']}"
    edited = boss.patch(path, {"version": 1, "lines": lines}).json()
    assert edited["receipt"]["lines"] == lines


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"total": {"amount_minor": 1.5, "currency": "USD"}}, "total.amount_minor"),
        ({"total": {"amount_minor": 100, "currency": "PKR"}}, "total"),
        ({"total": None}, "total"),
        ({"issued_on": None}, "issued_on"),
        ({"issued_on": "2026-02-30"}, "issued_on"),
        ({"status": "approved"}, "status"),
    ],
)
def test_edits_that_make_no_sense(
    boss: Person, desk: Desk, change: dict[str, Any], field: str
) -> None:
    receipt = desk.add_and_read(boss, "01-cloudharbor-dec.pdf")["receipt"]
    response = boss.patch(f"/v1/receipts/{receipt['id']}", {"version": 1, **change})
    assert response.status_code == 422
    assert response.json()["field"] == field


def test_correcting_the_amount_can_reveal_a_duplicate(boss: Person, desk: Desk) -> None:
    def misread(form: dict[str, Any]) -> None:
        form["total"] = "Rs 3,950"

    desk.add_and_read(boss, "04-zipway-ride.pdf")
    photo = desk.add_and_read(boss, "05-zipway-ride-photo.jpg", change=misread)
    assert not photo["possible_duplicate"]
    total = {"amount_minor": 385000, "currency": "PKR"}
    fixed = boss.patch(f"/v1/receipts/{photo['receipt']['id']}", {"version": 1, "total": total})
    assert fixed.json()["possible_duplicate"]


# Duplicates


def test_removing_and_keeping_a_duplicate(boss: Person, desk: Desk, urls: Urls) -> None:
    desk.add_and_read(boss, "04-zipway-ride.pdf")
    photo = desk.add_and_read(boss, "05-zipway-ride-photo.jpg")
    path = f"/v1/documents/{photo['id']}/resolve-duplicate"
    removed = boss.post(path, {"action": "remove"}).json()
    assert removed["status"] == "duplicate"
    edit = boss.patch(f"/v1/receipts/{photo['receipt']['id']}", {"version": 1, "tax": usd(1)})
    assert edit.json()["code"] == "closed"
    assert boss.post(path, {"action": "remove"}).status_code == 409
    back = boss.post(path, {"action": "keep"}).json()
    assert back["status"] in ("ready", "needs_check")
    assert not back["possible_duplicate"]
    assert boss.post(path, {"action": "keep"}).status_code == 409
    actions = [row[0] for row in audit(urls, boss, "document.duplicate%")]
    assert actions == ["document.duplicate_remove", "document.duplicate_keep"]
    # Keeping is remembered: a later edit does not flag it again.
    receipt = back["receipt"]
    body = {"version": receipt["version"], "issued_on": receipt["issued_on"]}
    assert not boss.patch(f"/v1/receipts/{receipt['id']}", body).json()["possible_duplicate"]


def test_the_one_added_later_is_the_duplicate_even_if_it_is_read_first(
    boss: Person, desk: Desk
) -> None:
    pdf, jpg = "04-zipway-ride.pdf", "05-zipway-ride-photo.jpg"
    first = desk.add(boss, pdf).json()["document"]["id"]
    second = desk.add(boss, jpg).json()["document"]["id"]
    assert not desk.read(boss, second, jpg)["possible_duplicate"]
    original = desk.read(boss, first, pdf)
    assert not original["possible_duplicate"]
    photo = boss.get(f"/v1/documents/{second}").json()
    assert photo["possible_duplicate"]
    assert photo["status"] == "needs_check"
    assert photo["duplicate"]["original"]["id"] == first
    assert "Found" in photo["events"][-1]["message"]


def test_editing_the_original_respects_keep_both(boss: Person, desk: Desk) -> None:
    ride = desk.add_and_read(boss, "04-zipway-ride.pdf")
    photo = desk.add_and_read(boss, "05-zipway-ride-photo.jpg")
    boss.post(f"/v1/documents/{photo['id']}/resolve-duplicate", {"action": "keep"})
    receipt = ride["receipt"]
    body = {"version": 1, "issued_on": receipt["issued_on"]}
    assert not boss.patch(f"/v1/receipts/{receipt['id']}", body).json()["possible_duplicate"]
    assert not boss.get(f"/v1/documents/{photo['id']}").json()["possible_duplicate"]


def test_correcting_the_original_can_clear_its_duplicate(boss: Person, desk: Desk) -> None:
    ride = desk.add_and_read(boss, "04-zipway-ride.pdf")
    photo = desk.add_and_read(boss, "05-zipway-ride-photo.jpg")
    total = {"amount_minor": 400000, "currency": "PKR"}
    edited = boss.patch(f"/v1/receipts/{ride['receipt']['id']}", {"version": 1, "total": total})
    assert not edited.json()["possible_duplicate"]
    assert not boss.get(f"/v1/documents/{photo['id']}").json()["possible_duplicate"]


# Vendors


def vendors(person: Person) -> list[str]:
    return [vendor["name"] for vendor in person.get("/v1/vendors").json()["items"]]


def called(name: str) -> Any:
    def change(form: dict[str, Any]) -> None:
        form["vendor"] = name

    return change


def test_renaming_asks_first_and_writes_one_event_for_each_receipt(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    first = desk.add_and_read(boss, NOV)
    second = desk.add_and_read(boss, DEC)
    assert vendors(boss) == ["Pixelbench"]
    path = f"/v1/receipts/{second['receipt']['id']}/vendor"

    preview = boss.post(f"{path}/preview", {"name": "Pixelbench Design"}).json()
    assert preview == {
        "vendor_name": "Pixelbench Design",
        "renames": True,
        "other_receipts": 1,
    }
    assert vendors(boss) == ["Pixelbench"], "looking must not change anything"

    wanted = {"name": "Pixelbench Design", "version": 1, "apply_to": "all"}
    for number in (None, 0, 2):
        refused = boss.post(path, {**wanted, "other_receipts": number})
        assert refused.status_code == 409
        assert refused.json()["code"] == "count_changed"
    assert vendors(boss) == ["Pixelbench"]

    done = boss.post(path, {**wanted, "other_receipts": 1})
    assert done.status_code == 200, done.text
    assert vendors(boss) == ["Pixelbench Design"]
    other = boss.get(f"/v1/documents/{first['id']}").json()
    assert other["receipt"]["vendor"]["name"] == "Pixelbench Design"
    events = audit(urls, boss, "receipt.vendor_changed")
    assert {event[1] for event in events} == {first["receipt"]["id"], second["receipt"]["id"]}
    assert len(events) == 2
    for event in events:
        assert event[2]["vendor"] == "Pixelbench"
        assert event[3]["vendor"] == "Pixelbench Design"


def test_the_spelling_is_known_next_time(boss: Person, desk: Desk) -> None:
    first = desk.add_and_read(boss, NOV)
    path = f"/v1/receipts/{first['receipt']['id']}/vendor"
    boss.post(
        path, {"name": "Canvas Tools", "version": 1, "apply_to": "all", "other_receipts": 0}
    ).raise_for_status()
    later = desk.add_and_read(boss, DEC)
    assert later["receipt"]["vendor"]["name"] == "Canvas Tools"
    assert "Recognized Canvas Tools" in [event["message"] for event in later["events"]]


def test_joining_two_vendors(boss: Person, desk: Desk, urls: Urls) -> None:
    desk.add_and_read(boss, "02-modelyard-dec.pdf")
    one = desk.add_and_read(boss, NOV, change=called("MODELYARD* API USAGE"))
    two = desk.add_and_read(boss, DEC, change=called("MODELYARD* API USAGE"))
    assert vendors(boss) == ["Modelyard AI", "MODELYARD* API USAGE"]
    assert one["receipt"]["similar_vendor"]["name"] == "Modelyard AI"
    path = f"/v1/receipts/{one['receipt']['id']}/vendor"
    choice = {"vendor_id": one["receipt"]["similar_vendor"]["id"]}
    preview = boss.post(f"{path}/preview", choice).json()
    assert preview == {"vendor_name": "Modelyard AI", "renames": False, "other_receipts": 1}
    joined = boss.post(path, {**choice, "version": 1, "apply_to": "all", "other_receipts": 1})
    assert joined.status_code == 200, joined.text
    assert vendors(boss) == ["Modelyard AI"]
    moved = boss.get(f"/v1/documents/{two['id']}").json()["receipt"]
    assert moved["vendor"]["name"] == "Modelyard AI"
    assert moved["version"] == 2
    assert len(audit(urls, boss, "receipt.vendor_changed")) == 2


def test_changing_only_this_receipt(boss: Person, desk: Desk, urls: Urls) -> None:
    first = desk.add_and_read(boss, NOV)
    second = desk.add_and_read(boss, DEC)
    path = f"/v1/receipts/{second['receipt']['id']}/vendor"
    boss.post(path, {"name": "Someone Else", "version": 1, "apply_to": "this"}).raise_for_status()
    assert sorted(vendors(boss)) == ["Pixelbench", "Someone Else"]
    assert boss.get(f"/v1/documents/{first['id']}").json() == first
    assert len(audit(urls, boss, "receipt.vendor_changed")) == 1


def test_a_member_changes_only_their_own_receipt(
    boss: Person, desk: Desk, member_of: Any, urls: Urls
) -> None:
    theirs = desk.add_and_read(boss, NOV)
    member = member_of(boss)
    mine = desk.add_and_read(member, DEC)
    path = f"/v1/receipts/{mine['receipt']['id']}/vendor"
    body = {"name": "Canvas Tools", "version": 1}
    # The preview does not tell a member that others exist.
    assert member.post(f"{path}/preview", {"name": "Canvas Tools"}).json()["other_receipts"] == 0
    refused = member.post(path, {**body, "apply_to": "all", "other_receipts": 1})
    assert refused.status_code == 403
    changed = member.post(path, {**body, "apply_to": "this"}).json()
    assert changed["receipt"]["vendor"]["name"] == "Canvas Tools"
    assert boss.get(f"/v1/documents/{theirs['id']}").json() == theirs
    # Nothing was taught: the next one is read as before.
    later = desk.add_and_read(boss, "02-modelyard-dec.pdf", change=called("Pixelbench"))
    assert later["receipt"]["vendor"]["name"] == "Pixelbench"
    assert vendors(member) == ["Canvas Tools"]


def test_a_member_cannot_use_a_vendor_they_have_not_seen(
    boss: Person, desk: Desk, member_of: Any
) -> None:
    hidden = desk.add_and_read(boss, NOV)["receipt"]["vendor"]
    member = member_of(boss)
    mine = desk.add_and_read(member, "02-modelyard-dec.pdf")
    path = f"/v1/receipts/{mine['receipt']['id']}/vendor"
    choice = {"vendor_id": hidden["id"]}
    for response in (
        member.post(f"{path}/preview", choice),
        member.post(path, {**choice, "version": 1, "apply_to": "this"}),
    ):
        assert response.json()["code"] == "unknown_vendor"
        assert hidden["name"] not in response.text


def test_confirming_an_unsure_vendor(boss: Person, desk: Desk, urls: Urls) -> None:
    photo = desk.add_and_read(boss, "11-tea-cash.jpg")
    receipt = photo["receipt"]
    path = f"/v1/receipts/{receipt['id']}/vendor"
    body = {"vendor_id": receipt["vendor"]["id"], "version": 1, "apply_to": "this"}
    done = boss.post(path, body).json()
    assert done["receipt"]["fields"]["vendor"]["by_person"] is True
    assert [row[0] for row in audit(urls, boss)][-1] == "receipt.vendor_confirmed"


def test_moving_past_receipts_can_reveal_a_duplicate(boss: Person, desk: Desk) -> None:
    desk.add_and_read(boss, "04-zipway-ride.pdf")
    photo = desk.add_and_read(boss, "05-zipway-ride-photo.jpg", change=called("Zpwy"))
    assert not photo["possible_duplicate"]
    first = boss.get("/v1/vendors").json()["items"][0]
    path = f"/v1/receipts/{photo['receipt']['id']}/vendor"
    body = {"vendor_id": first["id"], "version": 1, "apply_to": "all", "other_receipts": 0}
    assert boss.post(path, body).json()["possible_duplicate"]
