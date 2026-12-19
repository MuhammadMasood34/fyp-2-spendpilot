"""From an approved receipt to a client statement: splits, rules and statements."""

import csv
import io
from typing import Any

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import act_as
from tests.conftest import MakePerson, Person, Urls
from tests.desk import Desk
from tests.splitter import (
    approve,
    issue,
    make_project,
    shares,
    split_charge,
    statement_for,
)
from tests.teller import (
    STATEMENT,
    bring_in,
    charge_called,
    document,
    open_account,
    type_rate,
    type_sample_rates,
)

CLOUD, MODEL = "01-cloudharbor-dec.pdf", "02-modelyard-dec.pdf"
NOV, DEC, RIDE = "06-pixelbench-nov.pdf", "07-pixelbench-dec.pdf", "04-zipway-ride.pdf"


class Studio:
    """A software house that bills in rupees, with three client projects and one internal."""

    def __init__(self, boss: Person) -> None:
        self.boss = boss
        self.harbor = make_project(boss, "Harbor", client="Harbor Clinics", headcount=4)
        self.fleetline = make_project(boss, "Fleetline", client="Fleetline Logistics", headcount=2)
        self.souk = make_project(boss, "Souk", client="Souk Market", headcount=3)
        self.internal = make_project(boss, "Internal", client=None, headcount=1)

    def bank(self) -> None:
        bring_in(self.boss, open_account(self.boss), STATEMENT)
        type_sample_rates(self.boss)


@pytest.fixture
def studio(owner: MakePerson) -> Studio:
    return Studio(owner("Northstar Labs", "PKR"))


def audit(urls: Urls, person: Person, like: str) -> list[Any]:
    with psycopg.connect(urls.admin) as connection:
        return connection.execute(
            "select action, before, after from audit_events "
            "where org_id = %s and action like %s order by created_at, id",
            [person.org_id, like],
        ).fetchall()


def adds_up(lines: list[Any], total: int) -> bool:
    return (
        sum(line["amount"]["amount_minor"] for line in lines) == total
        and sum(line["share_bp"] for line in lines) == 10_000
    )


def suggestion_as_split(suggestion: Any) -> dict[str, Any]:
    method = suggestion["method"]
    parts = []
    for line in suggestion["lines"]:
        part: dict[str, Any] = {"project_id": line["project_id"]}
        if method == "percentage":
            part["share_bp"] = line["share_bp"]
        if method == "by_line":
            part["weight"] = line["weight"]
        parts.append(part)
    return {"method": method, "parts": parts}


# The whole way, from a receipt to a client statement


def test_from_an_uploaded_receipt_to_a_client_statement(
    studio: Studio, desk: Desk, urls: Urls
) -> None:
    boss = studio.boss
    read = desk.add_and_read(boss, CLOUD)
    studio.bank()
    opened = document(boss, read["id"])
    panel = opened["bank"]["splitting"]
    booked = panel["booked"]["amount_minor"]
    suggestion = panel["suggestion"]
    assert suggestion["source"] == "lines"
    assert "names its project" in suggestion["reason"]
    assert adds_up(suggestion["lines"], booked)
    names = [line["project_name"] for line in suggestion["lines"]]
    assert names == ["Harbor", "Fleetline", "Souk", "Internal"]

    response = approve(boss, opened, suggestion_as_split(suggestion))
    assert response.status_code == 200, response.text
    done = response.json()
    assert done["status"] == "approved"
    assert done["approval"]["booked"]["amount_minor"] == booked
    assert adds_up(done["approval"]["split"]["lines"], booked)
    assert sorted(action for action, _, _ in audit(urls, boss, "%")[-4:]) == [
        "charge.matched",
        "document.approved",
        "match.confirmed",
        "split.saved",
    ]

    harbor_part = next(
        line for line in done["approval"]["split"]["lines"] if line["project_name"] == "Harbor"
    )
    summary = boss.get(f"/v1/projects/{studio.harbor['id']}/summary?month=2026-12-01").json()
    assert summary["spent"] == harbor_part["amount"]
    assert [item["charge_id"] for item in summary["charges"]] == [done["approval"]["charge"]["id"]]

    statement = statement_for(boss, studio.harbor["id"], "2026-12-14")
    assert statement["state"] == "draft"
    assert statement["costs"] == harbor_part["amount"]
    edited = boss.patch(
        f"/v1/statements/{statement['id']}", {"version": statement["version"], "markup_bp": 1_000}
    ).json()
    costs = harbor_part["amount"]["amount_minor"]
    markup = (costs * 1_000 + 5_000) // 10_000
    assert edited["markup"]["amount_minor"] == markup
    issued = issue(boss, edited)
    assert issued.status_code == 200, issued.text
    assert issued.json()["state"] == "issued"
    assert issued.json()["total"]["amount_minor"] == costs + markup

    # Its split is locked now, and the refusal says which statement holds it
    charge_id = done["approval"]["charge"]["id"]
    locked = split_charge(boss, charge_id, shares((studio.internal["id"], 10_000)))
    assert locked.status_code == 409
    assert locked.json()["message"] == (
        "This split is on the issued client statement for Harbor, December 2026. "
        "Void that statement to free it."
    )
    receipt = done["receipt"]
    undo = boss.post(f"/v1/receipts/{receipt['id']}/approve/undo", {"version": receipt["version"]})
    assert undo.status_code == 409
    assert "Harbor, December 2026" in undo.json()["message"]
    again = boss.get(f"/v1/statements/{statement['id']}").json()
    assert again["lines"] == issued.json()["lines"]

    sheet = boss.get(f"/v1/statements/{statement['id']}/csv")
    assert sheet.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(sheet.text)))
    assert rows[0] == ["Item", "Date", "Share", "Amount", "Currency"]
    assert rows[-1][0] == "To invoice"
    assert rows[-1][3] == f"{(costs + markup) // 100}.{(costs + markup) % 100:02}"

    voided = boss.post(
        f"/v1/statements/{statement['id']}/void",
        {"version": issued.json()["version"], "markup_bp": 1_000},
    )
    assert voided.json()["state"] == "voided"
    assert split_charge(boss, charge_id, shares((studio.internal["id"], 10_000))).status_code == 200
    assert boss.get(f"/v1/statements/{statement['id']}").json()["lines"] == again["lines"]
    history = boss.get(f"/v1/charges/{charge_id}/split-history").json()["versions"]
    assert [version["version"] for version in history] == [2, 1]


def test_every_split_adds_up_to_the_booked_cost_exactly(studio: Studio) -> None:
    boss = studio.boss
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")  # Rs 24,355: not divisible by three
    total = charge["booked"]["amount_minor"]
    three = [studio.harbor["id"], studio.fleetline["id"], studio.souk["id"]]
    choices = [
        {"method": "equal", "parts": [{"project_id": p} for p in three]},
        shares((three[0], 3_333), (three[1], 3_333), (three[2], 3_334)),
        {"method": "headcount", "parts": [{"project_id": p} for p in three]},
        {
            "method": "amount",
            "parts": [
                {"project_id": three[0], "amount": {"amount_minor": 1, "currency": "PKR"}},
                {"project_id": three[1], "amount": {"amount_minor": total - 1, "currency": "PKR"}},
            ],
        },
        {"method": "by_line", "parts": [{"project_id": p, "weight": 7} for p in three]},
    ]
    for choice in choices:
        preview = boss.post("/v1/splits/preview", {"charge_id": charge["id"], "split": choice})
        assert preview.status_code == 200, preview.text
        saved = split_charge(boss, charge["id"], choice)
        assert saved.status_code == 200, saved.text
        current = saved.json()["current"]
        assert adds_up(current["lines"], total), choice
        assert [line["amount"] for line in current["lines"]] == [
            line["amount"] for line in preview.json()["lines"]
        ]
    equal = boss.get(f"/v1/charges/{charge['id']}/split-history").json()["versions"][-1]
    assert [line["amount"]["amount_minor"] for line in equal["lines"]] == [
        811_834,
        811_833,
        811_833,
    ]

    restored = boss.post(
        f"/v1/charges/{charge['id']}/split/restore", {"based_on": 5, "version": 1}
    ).json()
    assert restored["current"]["version"] == 6
    assert [line["amount"] for line in restored["current"]["lines"]] == [
        line["amount"] for line in equal["lines"]
    ]


@pytest.mark.parametrize(
    ("choice", "message"),
    [
        ({"method": "percentage", "parts": [{"project_id": "P", "share_bp": 9_999}]}, "100%"),
        ({"method": "amount", "parts": [{"project_id": "P", "amount": None}]}, "amount"),
        ({"method": "percentage", "parts": [{"project_id": "P", "share_bp": 5_000}] * 2}, "once"),
    ],
)
def test_a_split_that_does_not_add_up_is_refused(
    studio: Studio, choice: dict[str, Any], message: str
) -> None:
    boss = studio.boss
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")
    for part in choice["parts"]:
        part["project_id"] = studio.harbor["id"]
    response = split_charge(boss, charge["id"], choice)
    assert response.status_code == 422
    assert message in response.json()["message"]
    assert boss.get(f"/v1/charges/{charge['id']}/split").json()["current"] is None


def test_the_database_refuses_a_split_that_does_not_add_up(
    studio: Studio, urls: Urls, app_sessions: Any
) -> None:
    """The second lock: even code that skipped the checks can't save a wrong split."""
    boss = studio.boss
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")
    split_charge(boss, charge["id"], shares((studio.harbor["id"], 10_000)))
    with app_sessions() as session:
        act_as(session, org_id=boss.org_id)
        with pytest.raises(DBAPIError, match="permission denied"):
            session.execute(text("update split_lines set amount_minor = amount_minor - 1"))
    with app_sessions() as session:
        act_as(session, org_id=boss.org_id)
        session.execute(text("update split_sets set is_current = false"))
        session.execute(
            text(
                "insert into split_sets (org_id, charge_id, version, method, reason, is_current) "
                "select org_id, charge_id, 2, 'percentage', 'x', true from split_sets"
            )
        )
        session.execute(
            text(
                "insert into split_lines (org_id, split_set_id, project_id, share_bp, "
                "amount_minor, billing) select org_id, id, :project, 10000, 1, 'billable' "
                "from split_sets where version = 2"
            ),
            {"project": studio.harbor["id"]},
        )
        with pytest.raises(DBAPIError, match="must add up to its booked amount"):
            session.execute(text("set constraints all immediate"))
    with app_sessions() as session:
        act_as(session, org_id=boss.org_id)
        with pytest.raises(DBAPIError, match="uq_split_sets_charge_id_current"):
            session.execute(
                text(
                    "insert into split_sets (org_id, charge_id, version, method, reason, "
                    "is_current) select org_id, charge_id, 99, method, reason, true "
                    "from split_sets"
                )
            )
    history = boss.get(f"/v1/charges/{charge['id']}/split-history").json()["versions"]
    assert len(history) == 1
    assert adds_up(history[0]["lines"], charge["booked"]["amount_minor"])


# Suggestions


def test_a_rule_fills_in_the_next_charge_and_a_person_still_approves(
    studio: Studio, desk: Desk, urls: Urls
) -> None:
    boss = studio.boss
    november, december = (desk.add_and_read(boss, name)["id"] for name in (NOV, DEC))
    studio.bank()
    half = shares((studio.harbor["id"], 5_000), (studio.souk["id"], 5_000))
    approved = approve(boss, document(boss, november), half, always=True)
    assert approved.status_code == 200, approved.text
    (rule,) = boss.get("/v1/rules").json()
    assert rule["vendor"]["name"] == "Pixelbench"
    assert [part["share_bp"] for part in rule["parts"]] == [5_000, 5_000]
    assert [action for action, _, _ in audit(urls, boss, "rule.%")] == ["rule.created"]

    opened = document(boss, december)
    assert opened["status"] == "ready", "a rule never approves"
    suggestion = opened["bank"]["splitting"]["suggestion"]
    assert suggestion["source"] == "rule"
    assert suggestion["reason"] == "Your rule for Pixelbench splits it with fixed shares."
    assert [line["share_bp"] for line in suggestion["lines"]] == [5_000, 5_000]
    booked = opened["bank"]["splitting"]["booked"]["amount_minor"]
    assert adds_up(suggestion["lines"], booked)

    preview = boss.post(f"/v1/rules/{rule['id']}/preview").json()
    assert [charge["posted_on"] for charge in preview["charges"]] == ["2026-12-04"]

    off = boss.patch(f"/v1/rules/{rule['id']}", {"version": rule["version"], "enabled": False})
    assert off.json()["enabled"] is False
    assert document(boss, december)["bank"]["splitting"]["suggestion"]["source"] != "rule"
    done = approve(boss, opened, suggestion_as_split(suggestion))
    assert done.status_code == 200, done.text
    assert done.json()["approval"]["split"]["rule_id"] is None  # the rule was off


def test_a_rule_reaches_a_charge_with_no_receipt_through_confirmed_bank_text(
    studio: Studio, desk: Desk, urls: Urls
) -> None:
    """The text "MODELYARD* API USAGE" was confirmed for Modelyard AI, so the next charge
    with that text is Modelyard AI's, receipt or not. Cleaned text alone is never enough."""
    boss = studio.boss
    model = desk.add_and_read(boss, MODEL)["id"]
    studio.bank()
    clients = [studio.harbor["id"], studio.fleetline["id"], studio.souk["id"]]
    equal = {"method": "equal", "parts": [{"project_id": pid} for pid in clients]}
    assert approve(boss, document(boss, model), equal, always=True).status_code == 200
    (rule,) = boss.get("/v1/rules").json()

    lone = charge_called(boss, "MODELYARD", day="12-12")
    panel = boss.get(f"/v1/charges/{lone['id']}/split").json()
    assert panel["suggestion"]["source"] == "rule"
    assert panel["suggestion"]["reason"].startswith("Your rule for Modelyard AI")
    assert adds_up(panel["suggestion"]["lines"], panel["booked"]["amount_minor"])
    assert (
        boss.get(f"/v1/charges/{lone['id']}").json()["splitting"]["suggestion"]["rule_id"]
        == (rule["id"])
    )
    preview = boss.post(f"/v1/rules/{rule['id']}/preview").json()
    assert [charge["id"] for charge in preview["charges"]] == [lone["id"]]

    # Text that only cleans to the same words names no vendor.
    def describe(words: str) -> None:
        with psycopg.connect(urls.admin) as connection:
            connection.execute(
                "update charges set description = %s where id = %s", [words, lone["id"]]
            )

    describe("MODELYARD 4471")
    panel = boss.get(f"/v1/charges/{lone['id']}/split").json()
    assert panel["suggestion"]["source"] != "rule"
    assert boss.post(f"/v1/rules/{rule['id']}/preview").json()["charges"] == []
    describe("MODELYARD* API USAGE")

    # Kept as the rule said, the saved split names the rule.
    saved = split_charge(boss, lone["id"], equal)
    assert saved.status_code == 200, saved.text
    assert saved.json()["current"]["rule_id"] == rule["id"]
    assert saved.json()["current"]["reason"] == "From your rule, saved by a person."
    assert boss.post(f"/v1/rules/{rule['id']}/preview").json()["charges"] == []


def test_suggestions_come_in_the_owners_order_and_say_where_from(
    studio: Studio, desk: Desk, urls: Urls
) -> None:
    boss = studio.boss
    ride = desk.add_and_read(boss, RIDE, project_id=studio.fleetline["id"])["id"]
    studio.bank()
    suggestion = document(boss, ride)["bank"]["splitting"]["suggestion"]
    assert suggestion["source"] == "uploader"
    assert "chose Fleetline when adding the receipt" in suggestion["reason"]

    internet = charge_called(boss, "OFFICE INTERNET")
    headcount = boss.get(f"/v1/charges/{internet['id']}/split").json()["suggestion"]
    assert headcount["source"] == "headcount"
    assert headcount["reason"].endswith("Harbor 4, Fleetline 2, Souk 3, Internal 1.")

    # The last three of a vendor agree
    vendor = boss.get("/v1/rules/vendors").json()[0]["id"]
    texts = ("VIDCALL", "CODEVAULT", "CLIFTON BOOKS", "ATM WITHDRAWAL")
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "update charges set vendor_id = %s where org_id = %s and ("
            + " or ".join(["description like %s"] * len(texts))
            + ")",
            [vendor, boss.org_id, *[f"{text}%" for text in texts]],
        )
    same = shares((studio.harbor["id"], 2_500), (studio.internal["id"], 7_500))
    for words in texts[:3]:
        assert split_charge(boss, charge_called(boss, words)["id"], same).status_code == 200
    last = charge_called(boss, "ATM WITHDRAWAL")
    found = boss.get(f"/v1/charges/{last['id']}/split").json()["suggestion"]
    assert found["source"] == "last_splits"
    assert [line["share_bp"] for line in found["lines"]] == [2_500, 7_500]
    split_charge(boss, charge_called(boss, "VIDCALL")["id"], shares((studio.souk["id"], 10_000)))
    found = boss.get(f"/v1/charges/{last['id']}/split").json()["suggestion"]
    assert found["source"] == "headcount", "two of three is not enough"


def test_with_nothing_to_go_on_a_person_is_asked(owner: MakePerson) -> None:
    boss = owner("Quiet Studio", "PKR")
    make_project(boss, "Harbor")  # no headcount
    make_project(boss, "Souk", client="Souk Market")
    bring_in(boss, open_account(boss), STATEMENT)
    internet = charge_called(boss, "OFFICE INTERNET")
    assert boss.get(f"/v1/charges/{internet['id']}/split").json()["suggestion"] is None


def test_with_one_project_all_of_it_goes_there_and_headcount_is_not_mentioned(
    owner: MakePerson,
) -> None:
    boss = owner("Luna Logistics", "PKR")
    make_project(boss, "Logistics", client="Talha", headcount=1)
    archived = make_project(boss, "Old work", client="Talha", headcount=3)
    gone = boss.patch(
        f"/v1/projects/{archived['id']}", {"version": archived["version"], "archived": True}
    )
    assert gone.status_code == 200, gone.text
    bring_in(boss, open_account(boss), STATEMENT)
    internet = charge_called(boss, "OFFICE INTERNET")
    found = boss.get(f"/v1/charges/{internet['id']}/split").json()["suggestion"]
    assert found["source"] == "only_project"
    assert found["reason"] == "All of this goes to Logistics."
    assert "headcount" not in found["reason"].lower()
    assert [line["share_bp"] for line in found["lines"]] == [10_000]


# Approving


def test_a_charge_waiting_for_a_rate_cannot_be_split_or_approved(
    owner: MakePerson, desk: Desk
) -> None:
    boss = owner("Northstar Labs", "USD")
    harbor = make_project(boss, "Harbor")
    read = desk.add_and_read(boss, CLOUD)
    bring_in(boss, open_account(boss), STATEMENT)  # rupees, and no rate typed
    charge = charge_called(boss, "CLOUDHARBOR")
    assert charge["booked"] is None
    response = split_charge(boss, charge["id"], shares((harbor["id"], 10_000)))
    assert response.status_code == 409
    assert response.json()["code"] == "waiting_for_rate"
    opened = document(boss, read["id"])
    refused = approve(boss, opened, shares((harbor["id"], 10_000)), charge_id=charge["id"])
    assert refused.status_code == 422
    assert refused.json()["code"] == "no_rate"
    assert document(boss, read["id"])["status"] == "ready"


def test_undoing_an_approval_puts_back_what_was_there(studio: Studio, desk: Desk) -> None:
    boss = studio.boss
    read = desk.add_and_read(boss, RIDE)
    studio.bank()
    ride = charge_called(boss, "ZIPWAY")
    # Split before the receipt was approved, as for a charge on the "No receipt" list
    split_charge(boss, ride["id"], shares((studio.harbor["id"], 10_000)))
    opened = document(boss, read["id"])
    assert opened["bank"]["splitting"]["current"]["version"] == 1
    done = approve(boss, opened, shares((studio.fleetline["id"], 10_000))).json()
    assert done["approval"]["split"]["version"] == 2
    receipt = done["receipt"]
    undone = boss.post(
        f"/v1/receipts/{receipt['id']}/approve/undo", {"version": receipt["version"]}
    )
    assert undone.status_code == 200, undone.text
    back = undone.json()
    assert back["status"] == "ready"
    assert back["bank"]["match"]["state"] == "proposed", "the match it confirmed is undone too"
    assert [line["project_name"] for line in back["bank"]["splitting"]["current"]["lines"]] == [
        "Harbor"
    ]
    history = boss.get(f"/v1/charges/{ride['id']}/split-history").json()["versions"]
    assert [version["version"] for version in history] == [2, 1]


def test_a_corrected_rate_can_update_an_approved_receipt_when_agreed(
    studio: Studio, desk: Desk, urls: Urls
) -> None:
    """Approving must not take a confirmed match out of "Update them too"."""
    boss = studio.boss
    cloud = desk.add_and_read(boss, CLOUD)["id"]
    studio.bank()
    by_line = document(boss, cloud)["bank"]["splitting"]["suggestion"]
    assert approve(boss, document(boss, cloud), suggestion_as_split(by_line)).status_code == 200
    charge = charge_called(boss, "CLOUDHARBOR")
    fee = boss.get(f"/v1/charges/{charge['id']}").json()["fee"]["amount_minor"]
    assert fee == 539177  # Rs 185,107 less $638.42 at 281.5

    assert type_rate(boss, "2026-12-13", "283", confirmed_matches=1).status_code == 201  # kept
    assert boss.get(f"/v1/charges/{charge['id']}").json()["fee"]["amount_minor"] == fee

    agreed = type_rate(boss, "2026-12-13", "284", confirmed_matches=1, update_confirmed=True)
    assert agreed.status_code == 201, agreed.text
    detail = boss.get(f"/v1/charges/{charge['id']}").json()
    assert detail["fee"]["amount_minor"] == 18510700 - 63842 * 284
    assert detail["booked"]["amount_minor"] == 18510700, "the bank charge stays the booked cost"
    assert document(boss, cloud)["status"] == "approved"
    split = detail["splitting"]["current"]
    assert split["version"] == 1
    assert adds_up(split["lines"], 18510700)
    ((_, before, after),) = audit(urls, boss, "match.rate_changed")
    assert (before["fx_rate_used"], after["fx_rate_used"]) == ("281.5", "284")


def test_an_approved_receipt_keeps_its_split_when_kept_as_it_is(studio: Studio, desk: Desk) -> None:
    """A charge split without a receipt: when its receipt comes, it is approved with that split."""
    boss = studio.boss
    studio.bank()
    ride = charge_called(boss, "ZIPWAY")
    split_charge(boss, ride["id"], shares((studio.souk["id"], 10_000)))
    opened = desk.add_and_read(boss, RIDE)
    opened = document(boss, opened["id"])
    done = approve(boss, opened, None)
    assert done.status_code == 200, done.text
    assert done.json()["approval"]["split"]["version"] == 1


def test_a_member_sees_that_their_receipt_was_approved_but_not_its_split(
    studio: Studio, desk: Desk, member_of: Any
) -> None:
    boss = studio.boss
    member = member_of(boss)
    read = desk.add_and_read(member, RIDE)
    studio.bank()
    approve(boss, document(boss, read["id"]), shares((studio.harbor["id"], 10_000)))
    seen = member.get(f"/v1/documents/{read['id']}").json()
    assert seen["status"] == "approved"
    assert seen["approval"]["split"] is None
    assert "Harbor" not in str(seen)
    for path in ("/v1/rules", f"/v1/projects/{studio.harbor['id']}/summary"):
        assert member.get(path).status_code == 403


def test_included_lines_never_go_on_a_client_statement(studio: Studio) -> None:
    boss = studio.boss
    retainer = make_project(boss, "Retainer", client="Harbor Clinics", billing="included")
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")
    saved = split_charge(
        boss, charge["id"], shares((studio.harbor["id"], 5_000), (retainer["id"], 5_000))
    ).json()
    assert [line["billing"] for line in saved["current"]["lines"]] == ["billable", "included"]
    refused = boss.post(f"/v1/projects/{retainer['id']}/statements", {"period": "2026-12-01"})
    assert (refused.status_code, refused.json()["code"]) == (409, "nothing_to_bill")
    assert len(statement_for(boss, studio.harbor["id"], "2026-12-01")["lines"]) == 1
    internal = split_charge(boss, charge["id"], shares((studio.internal["id"], 10_000))).json()
    assert internal["current"]["lines"][0]["billing"] == "internal"


def test_issuing_leaves_no_empty_draft_behind(studio: Studio) -> None:
    boss = studio.boss
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")
    split_charge(boss, charge["id"], shares((studio.harbor["id"], 10_000)))
    statement = statement_for(boss, studio.harbor["id"], "2026-12-01")
    assert issue(boss, statement).status_code == 200
    again = boss.post(f"/v1/projects/{studio.harbor['id']}/statements", {"period": "2026-12-01"})
    assert (again.status_code, again.json()["code"]) == (409, "nothing_to_bill")
    listed = boss.get(f"/v1/projects/{studio.harbor['id']}/statements").json()
    assert [item["state"] for item in listed] == ["issued"]


def test_a_statement_cell_never_runs_as_a_formula(studio: Studio, urls: Urls) -> None:
    boss = studio.boss
    studio.bank()
    charge = charge_called(boss, "CODEVAULT")
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "update charges set description = '=HYPERLINK(\"http://x\")' where id = %s",
            [charge["id"]],
        )
    split_charge(boss, charge["id"], shares((studio.harbor["id"], 10_000)))
    statement = statement_for(boss, studio.harbor["id"], "2026-12-01")
    rows = list(csv.reader(io.StringIO(boss.get(f"/v1/statements/{statement['id']}/csv").text)))
    assert rows[1][0] == '\'=HYPERLINK("http://x")'


def test_a_project_shows_its_forecast_and_how_it_was_worked_out(studio: Studio) -> None:
    boss = studio.boss
    studio.bank()
    split_charge(
        boss,
        charge_called(boss, "PIXELBENCH", "11-04")["id"],
        shares((studio.harbor["id"], 10_000)),
    )
    split_charge(
        boss,
        charge_called(boss, "PIXELBENCH", "12-04")["id"],
        shares((studio.harbor["id"], 10_000)),
    )
    split_charge(
        boss, charge_called(boss, "CODEVAULT")["id"], shares((studio.harbor["id"], 10_000))
    )
    summary = boss.get(f"/v1/projects/{studio.harbor['id']}/summary?month=2026-12-01").json()
    forecast = summary["forecast"]
    assert forecast is not None
    fixed = sum(item["amount"]["amount_minor"] for item in forecast["subscriptions"])
    assert forecast["total"]["amount_minor"] == (
        fixed + forecast["rest_so_far"]["amount_minor"] + forecast["rest_later"]["amount_minor"]
    )
    assert forecast["days_passed"] + forecast["days_left"] == 31
    listed = boss.get("/v1/projects").json()["items"]
    assert {item["name"] for item in listed if item["spent_this_month"]["amount_minor"]} <= {
        "Harbor"
    }
