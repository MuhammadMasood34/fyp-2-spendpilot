"""From a receipt and a statement to a match that a person confirms."""

from typing import Any

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.desk import EXPECTED, Desk
from tests.teller import (
    STATEMENT,
    bring_in,
    charge_called,
    charges,
    confirm,
    document,
    open_account,
    type_rate,
    type_sample_rates,
)

CLOUD, MODEL, GRILL = "01-cloudharbor-dec.pdf", "02-modelyard-dec.pdf", "03-clifton-grill.jpg"
NOV, DEC = "06-pixelbench-nov.pdf", "07-pixelbench-dec.pdf"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "USD")


def audit(urls: Urls, person: Person, like: str) -> list[Any]:
    with psycopg.connect(urls.admin) as connection:
        return connection.execute(
            "select action, before, after, actor_id from audit_events "
            "where org_id = %s and action like %s order by created_at, id",
            [person.org_id, like],
        ).fetchall()


def ready(boss: Person, desk: Desk, *names: str, without_rate: str = "") -> list[Any]:
    """Read some samples, then import the statement and type the rates."""
    read = [desk.add_and_read(boss, name)["id"] for name in names]
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss, without=without_rate)
    return [document(boss, document_id) for document_id in read]


def test_the_samples_match_the_right_charges(boss: Person, desk: Desk) -> None:
    ids = {name: desk.add_and_read(boss, name)["id"] for name in sorted(EXPECTED)}
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    found = {}
    for name, document_id in ids.items():
        match = document(boss, document_id)["bank"]["match"]
        if match:
            assert match["state"] == "proposed", "nothing is confirmed by itself"
            found[name] = (match["charge"]["description"], match["charge"]["posted_on"])
    single = {
        name: (item["bank_description"], item["bank_date"])
        for name, item in EXPECTED.items()
        if item["bank_description"] and item["case"] != "one_payment_two_receipts"
    }
    assert found == single
    assert len(found) == 7

    unmatched = {
        (item["description"], item["posted_on"])
        for item in charges(boss, "&status=no_receipt")["items"]
    }
    assert ("MODELYARD* API USAGE", "2026-12-12") in unmatched, "the smaller decoy is not used"
    assert ("CLIFTON BOOKS KHI", "2026-12-11") in unmatched
    assert len(unmatched) == 7
    assert charges(boss, "&status=to_confirm")["charges"] == 7
    assert charges(boss, "&status=matched")["charges"] == 0


def test_the_card_fee_and_the_day_of_the_rate_are_explained(boss: Person, desk: Desk) -> None:
    (cloud,) = ready(boss, desk, CLOUD)
    reasons = cloud["bank"]["match"]["reasons"]
    assert reasons["amount"] == "converted"
    assert reasons["converted"] == {"amount_minor": 17971523, "currency": "PKR"}
    assert reasons["fee"] == {"amount_minor": 539177, "currency": "PKR"}
    assert reasons["fee_bp"] == 300
    assert reasons["rate"] == {
        "on": "2026-12-08",
        "base": "USD",
        "quote": "PKR",
        "rate": "281.5",
        "source": "Sample data",
    }


def test_without_the_rate_it_says_so_and_proposes_nothing(boss: Person, desk: Desk) -> None:
    """The owner asked for this one: take one rate away, and nobody guesses."""
    cloud, november = ready(boss, desk, CLOUD, NOV, without_rate="2026-12-08")
    assert november["bank"]["match"], "the other rates still work"
    bank = cloud["bank"]
    assert bank["match"] is None
    assert bank["missing_rate"] == {"base": "USD", "quote": "PKR", "dates": ["2026-12-14"]}
    receipt = cloud["receipt"]
    options = boss.get(f"/v1/receipts/{receipt['id']}/candidates").json()["items"]
    wanted = next(item for item in options if "CLOUDHARBOR" in item["charge"]["description"])
    assert wanted["reasons"]["amount"] == "no_rate"
    assert wanted["reasons"]["converted"] is None
    refused = confirm(boss, cloud, wanted["charge"]["id"])
    assert refused.status_code == 422
    assert refused.json()["code"] == "no_rate"
    assert "No rate for this date" in refused.json()["message"]
    # Typing the rate is all it takes.
    type_rate(boss, "2026-12-08").raise_for_status()
    assert document(boss, cloud["id"])["bank"]["match"]["charge"]["id"] == wanted["charge"]["id"]


def test_a_receipt_read_after_the_import_is_matched_by_the_worker(boss: Person, desk: Desk) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    cloud = desk.add_and_read(boss, CLOUD)
    assert cloud["bank"]["match"] is None
    assert cloud["events"][-1]["message"] == "Stopped matching: no exchange rate for the date"
    grill = desk.add_and_read(boss, GRILL)
    assert grill["bank"]["match"]["charge"]["description"] == "POS CLIFTON GRILL KHI"
    steps = [event["step"] for event in grill["events"]]
    assert steps[-2:] == ["searched", "matched"]


# Deciding


def test_confirming_undoing_and_the_history(boss: Person, desk: Desk, urls: Urls) -> None:
    (cloud,) = ready(boss, desk, CLOUD)
    done = confirm(boss, cloud)
    assert done.status_code == 200, done.text
    match = done.json()["bank"]["match"]
    assert match["state"] == "confirmed"
    charge = boss.get(f"/v1/charges/{match['charge']['id']}").json()
    assert charge["status"] == "matched"
    assert charge["vendor_name"] == "Cloudharbor Hosting"
    assert charge["fee"]["amount_minor"] == 539177
    assert charge["receipts"][0]["document_id"] == cloud["id"]
    ((_, before, after, actor),) = audit(urls, boss, "match.confirmed")
    assert (before["state"], after["state"]) == ("proposed", "confirmed")
    assert (after["fx_rate_used"], after["fx_rate_date"]) == ("281.5", "2026-12-08")
    assert actor is not None
    assert audit(urls, boss, "match.proposed")[0][3] is None, "the app proposed it, not a person"

    again = confirm(boss, done.json())
    assert again.json()["code"] == "already_matched"

    undone = boss.post(f"/v1/matches/{match['id']}/undo").json()
    assert undone["bank"]["match"]["state"] == "proposed"
    charge = boss.get(f"/v1/charges/{match['charge']['id']}").json()
    assert (charge["status"], charge["vendor_name"], charge["fee"]) == ("to_confirm", None, None)
    assert [row[0] for row in audit(urls, boss, "charge.%matched")] == [
        "charge.matched",
        "charge.unmatched",
    ]


def test_turning_one_down_offers_no_other_and_can_be_undone(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    (model,) = ready(boss, desk, MODEL)
    receipt, match = model["receipt"], model["bank"]["match"]
    body = {
        "receipt_id": receipt["id"],
        "charge_ids": [match["charge"]["id"]],
        "version": receipt["version"],
    }
    after = boss.post("/v1/matches/reject", body).json()
    assert after["bank"]["match"] is None
    assert after["bank"]["turned_down"] == 1
    # Matching again, for any reason, does not bring it back.
    type_rate(boss, "2026-12-09", "281.5").raise_for_status()
    assert document(boss, model["id"])["bank"]["match"] is None
    listed = boss.get(f"/v1/receipts/{receipt['id']}/candidates").json()
    assert [item["charge"]["id"] for item in listed["turned_down"]] == [match["charge"]["id"]]
    assert match["charge"]["id"] not in [item["charge"]["id"] for item in listed["items"]]
    back = boss.post(f"/v1/matches/{listed['turned_down'][0]['id']}/undo").json()
    assert back["bank"]["match"]["charge"]["id"] == match["charge"]["id"]
    assert len(audit(urls, boss, "match.rejection_undone")) == 1


def test_a_charge_takes_one_confirmed_receipt(boss: Person, desk: Desk) -> None:
    """Saddar's two receipts share one payment. Phase 5 allows that; now the second is refused."""
    first, second = ready(boss, desk, "08-saddar-print-a.pdf", "09-saddar-print-b.pdf")
    shared = charge_called(boss, "SADDAR")["id"]
    assert first["bank"]["match"] is None
    assert confirm(boss, first, shared).status_code == 200
    refused = confirm(boss, second, shared)
    assert refused.status_code == 409
    assert refused.json()["code"] == "charge_taken"


def test_a_person_can_find_a_charge_that_is_far_away(boss: Person, desk: Desk) -> None:
    (december,) = ready(boss, desk, DEC)
    path = f"/v1/receipts/{december['receipt']['id']}/candidates"
    near = [item["charge"]["description"] for item in boss.get(path).json()["items"]]
    assert near[0] == "PIXELBENCH SUBSCRIPTION"
    found = boss.get(f"{path}?q=20876").json()["items"]
    assert [item["charge"]["posted_on"] for item in found] == ["2026-11-04"]
    refund = boss.get(f"{path}?q=textloom").json()["items"]
    assert refund == [], "a refund can't pay for a purchase"
    picked = confirm(boss, december, found[0]["charge"]["id"]).json()
    assert picked["bank"]["match"]["charge"]["posted_on"] == "2026-11-04"
    wrong = charge_called(boss, "TEXTLOOM")["id"]
    boss.post(f"/v1/matches/{picked['bank']['match']['id']}/undo").raise_for_status()
    assert confirm(boss, december, wrong).json()["code"] == "wrong_direction"


def test_an_unsure_total_has_to_be_checked_first(boss: Person, desk: Desk) -> None:
    def blurry(form: dict[str, Any]) -> None:
        for note in form["notes"]:
            if note["field"] == "total":
                note["legible"] = "partly"

    grill = desk.add_and_read(boss, GRILL, change=blurry)
    bring_in(boss, open_account(boss), STATEMENT)
    grill = document(boss, grill["id"])
    assert "total" in grill["unsure"]
    assert grill["bank"]["match"], "it can still be proposed"
    assert confirm(boss, grill).json()["code"] == "not_ready"


def test_changing_the_total_reopens_a_confirmed_match(boss: Person, desk: Desk, urls: Urls) -> None:
    (cloud,) = ready(boss, desk, CLOUD)
    confirm(boss, cloud).raise_for_status()
    path = f"/v1/receipts/{cloud['receipt']['id']}"
    same = boss.patch(path, {"version": 1, "invoice_number": "X-1"}).json()
    assert same["bank"]["match"]["state"] == "confirmed", "other fields don't matter"
    total = {"amount_minor": 90000, "currency": "USD"}
    changed = boss.patch(path, {"version": 2, "total": total}).json()
    assert changed["bank"]["match"] is None
    assert charge_called(boss, "CLOUDHARBOR")["status"] == "no_receipt"
    assert len(audit(urls, boss, "match.reopened")) == 1


def test_renaming_a_vendor_follows_to_its_charge(boss: Person, desk: Desk) -> None:
    (cloud,) = ready(boss, desk, CLOUD)
    confirm(boss, cloud).raise_for_status()
    path = f"/v1/receipts/{cloud['receipt']['id']}/vendor"
    body = {"name": "Somebody Else", "version": 1, "apply_to": "this"}
    after = boss.post(path, body).json()
    assert after["bank"]["match"]["state"] == "confirmed"
    assert charge_called(boss, "CLOUDHARBOR")["vendor_name"] == "Somebody Else"


def test_a_suspected_duplicate_is_not_matched(boss: Person, desk: Desk) -> None:
    ride, photo = ready(boss, desk, "04-zipway-ride.pdf", "05-zipway-ride-photo.jpg")
    assert ride["bank"]["match"]["charge"]["description"] == "ZIPWAY RIDES KARACHI"
    assert photo["bank"]["match"] is None
    assert confirm(boss, photo, ride["bank"]["match"]["charge"]["id"]).json()["code"] == "not_ready"


# What a confirmed match protects


def test_a_corrected_rate_leaves_a_confirmed_match_alone_unless_agreed(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    cloud, model = ready(boss, desk, CLOUD, MODEL)
    confirm(boss, cloud).raise_for_status()
    new = {"on": "2026-12-08", "base": "USD", "quote": "PKR", "rate": "275", "source": "Corrected"}
    plan = boss.post("/v1/fx-rates/preview", new).json()
    assert plan["confirmed_matches"] == 1
    refused = boss.post("/v1/fx-rates", new)
    assert refused.status_code == 409
    assert refused.json()["code"] == "count_changed"

    kept = boss.post("/v1/fx-rates", {**new, "confirmed_matches": 1})
    assert kept.status_code == 201, kept.text
    charge = charge_called(boss, "CLOUDHARBOR")
    assert charge["booked"]["amount_minor"] == 65757
    reasons = document(boss, cloud["id"])["bank"]["match"]["reasons"]
    assert (reasons["rate"]["rate"], reasons["fee_bp"]) == ("281.5", 300)
    detail = boss.get(f"/v1/charges/{charge['id']}").json()
    assert detail["rate"]["rate"] == "281.5"
    # What nobody had confirmed uses the new rate.
    proposal = document(boss, model["id"])["bank"]["match"]["reasons"]
    assert proposal["rate"]["rate"] == "275"

    agreed = {**new, "rate": "276", "confirmed_matches": 1, "update_confirmed": True}
    assert boss.post("/v1/fx-rates", agreed).status_code == 201
    reasons = document(boss, cloud["id"])["bank"]["match"]["reasons"]
    assert reasons["rate"]["rate"] == "276"
    assert charge_called(boss, "CLOUDHARBOR")["booked"]["amount_minor"] == 67068
    assert len(audit(urls, boss, "match.rate_changed")) == 1


def test_after_undoing_the_newest_rate_counts(boss: Person, desk: Desk) -> None:
    (cloud,) = ready(boss, desk, CLOUD)
    done = confirm(boss, cloud).json()
    type_rate(boss, "2026-12-08", "275", confirmed_matches=1).raise_for_status()
    undone = boss.post(f"/v1/matches/{done['bank']['match']['id']}/undo").json()
    assert undone["bank"]["match"]["reasons"]["rate"]["rate"] == "275"
    assert charge_called(boss, "CLOUDHARBOR")["booked"]["amount_minor"] == 67312


def test_a_confirmed_match_teaches_the_fee_and_the_name(boss: Person, desk: Desk) -> None:
    november, cloud, model = ready(boss, desk, NOV, CLOUD, MODEL)
    assert not model["bank"]["match"]["reasons"]["usual_fee"]
    confirm(boss, november).raise_for_status()
    after = document(boss, model["id"])["bank"]["match"]
    assert after["reasons"]["usual_fee"]
    assert after["state"] == "proposed", "however sure it is, a person confirms"
    december = desk.add_and_read(boss, DEC)
    assert december["bank"]["match"]["reasons"]["vendor"] == "known"
    assert december["bank"]["match"]["reasons"]["confident"]
    assert cloud["bank"]["match"]


def test_undoing_a_match_forgets_its_bank_text_and_no_other_organization_learns_it(
    owner: MakePerson, boss: Person, desk: Desk
) -> None:
    november, december = ready(boss, desk, NOV, DEC)
    assert december["bank"]["match"]["reasons"]["vendor"] != "known"
    confirmed = confirm(boss, november)
    assert confirmed.status_code == 200
    assert document(boss, december["id"])["bank"]["match"]["reasons"]["vendor"] == "known"

    other = owner("Another Studio", "USD")
    (theirs,) = ready(other, desk, DEC)
    assert theirs["bank"]["match"]["reasons"]["vendor"] != "known", "learned in one org only"

    undone = boss.post(f"/v1/matches/{confirmed.json()['bank']['match']['id']}/undo")
    assert undone.status_code == 200
    after = document(boss, december["id"])["bank"]["match"]["reasons"]
    assert after["vendor"] != "known", "undoing the match forgets the text"


def test_matching_again_writes_nothing_new(boss: Person, desk: Desk, urls: Urls) -> None:
    ready(boss, desk, CLOUD, MODEL, NOV)
    before = len(audit(urls, boss, "match.%"))
    bring_in(boss, open_account(boss, name="Other"), "Date,Details,Debit,Credit\n13/12/2026,X,1,\n")
    assert len(audit(urls, boss, "match.%")) == before


# Members


def test_a_member_sees_only_a_confirmed_charge_on_their_own_receipt(
    boss: Person, desk: Desk, member_of: Any
) -> None:
    member = member_of(boss)
    mine = desk.add_and_read(member, CLOUD)["id"]
    ready(boss, desk)
    seen = document(member, mine)
    assert seen["bank"]["waiting"] is True
    assert seen["bank"]["match"] is None
    assert seen["match"] is None
    assert "CLOUDHARBOR.EXAMPLE" not in str(seen)
    assert confirm(boss, document(boss, mine)).status_code == 200
    seen = document(member, mine)
    assert seen["bank"]["match"]["charge"]["description"] == "CLOUDHARBOR.EXAMPLE SG"
    assert member.get("/v1/documents").json()["items"][0]["match"] == "confirmed"
    refused = member.post(f"/v1/matches/{seen['bank']['match']['id']}/undo")
    assert refused.status_code == 403
