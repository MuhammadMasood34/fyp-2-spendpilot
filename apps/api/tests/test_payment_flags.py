"""The payment check through the API: flags made once, decided by a person, kept per company."""

from typing import Any

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.teller import bring_in, open_account

# Rule 1 (CodeVault twice), rule 2 (Greenleaf far above usual), rule 3 (a big first payment to
# Skyline),
# and plenty of ordinary payments that must not be flagged.
STATEMENT = """Date,Description,Debit (PKR),Credit (PKR)
01/11/2026,OFFICE INTERNET,18500,
03/11/2026,GREENLEAF WHOLESALE,19000,
04/11/2026,PIXELBENCH SUBSCRIPTION,20876,
05/11/2026,CODEVAULT TEAM,24355,
07/11/2026,VIDCALL PRO MONTHLY,16527,
14/11/2026,CLOUDHARBOR.EXAMPLE SG,179880,
17/11/2026,GREENLEAF WHOLESALE,20000,
01/12/2026,OFFICE INTERNET,18500,
02/12/2026,GREENLEAF WHOLESALE,19500,
04/12/2026,PIXELBENCH SUBSCRIPTION,26095,
05/12/2026,CODEVAULT TEAM,24355,
05/12/2026,IBFT IN SOUK TRADERS 55120983,,22963.60
07/12/2026,CODEVAULT TEAM,24355,
07/12/2026,VIDCALL PRO MONTHLY,16527,
13/12/2026,MODELYARD* API USAGE,86520,
14/12/2026,CLOUDHARBOR.EXAMPLE SG,185107,
15/12/2026,GREENLEAF WHOLESALE,48000,
15/12/2026,SKYLINE IMPORTS,300000,
"""


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    person = owner("Northstar Labs", "PKR")
    bring_in(person, open_account(person), STATEMENT)
    return person


def flags(person: Person) -> list[Any]:
    response = person.get("/v1/bank-check")
    assert response.status_code == 200, response.text
    found: list[Any] = response.json()["flags"]
    return found


def test_each_rule_flags_its_example_and_nothing_else(boss: Person) -> None:
    words = sorted(flag["words"] for flag in flags(boss))
    assert words == [
        "Rs 24,355 to Codevault Team again, 2 days after the same amount on 5 Dec.",
        "Rs 300,000 to Skyline Imports, a seller you haven't paid before. "
        "Your highest payment until then was Rs 185,107.",
        "Rs 48,000. You usually pay Greenleaf Wholesale about Rs 19,500.",
    ]


def test_running_twice_makes_no_duplicates(boss: Person, urls: Urls) -> None:
    flags(boss)
    flags(boss)
    boss.get("/v1/home")
    with psycopg.connect(urls.admin) as connection:
        count = connection.execute(
            "select count(*) from payment_flags where org_id = %s", (str(boss.org_id),)
        ).fetchone()
    assert count == (3,)


def test_home_shows_at_most_three_open_ones(boss: Person) -> None:
    assert len(boss.get("/v1/home").json()["flags"]) == 3


def test_this_is_fine_clears_it_for_good(boss: Person) -> None:
    first = flags(boss)[0]
    after = boss.post(f"/v1/payment-flags/{first['id']}/decide", {"decision": "fine"}).json()
    assert first["id"] not in [flag["id"] for flag in after["flags"]]
    assert first["id"] not in [flag["id"] for flag in flags(boss)]
    team = boss.get("/v1/team").text
    assert "said a bank payment the app asked about is fine" in team


def test_not_ours_stays_marked_and_off_the_bill(boss: Person) -> None:
    project = boss.post("/v1/projects", {"name": "Harbor"}).json()
    metro = next(flag for flag in flags(boss) if "Greenleaf" in flag["words"])
    counted = boss.post(
        f"/v1/charges/{metro['charge_id']}/no-receipt", {"project_id": project["id"]}
    )
    assert counted.status_code == 200, counted.text
    bill = f"/v1/projects/{project['id']}/bill?month=2026-12-01"
    assert boss.get(bill).json()["subtotal"]["amount_minor"] == 4_800_000
    boss.post(f"/v1/payment-flags/{metro['id']}/decide", {"decision": "not_ours"})
    marked = next(flag for flag in flags(boss) if flag["id"] == metro["id"])
    assert marked["state"] == "not_ours"
    assert marked["decided_by"]
    assert boss.get(bill).json()["subtotal"]["amount_minor"] == 0


def test_another_company_sees_and_decides_nothing(boss: Person, owner: MakePerson) -> None:
    other = owner("Other Studio", "PKR")
    theirs = flags(boss)[0]
    assert other.get("/v1/bank-check").json()["flags"] == []
    assert other.get("/v1/home").json()["flags"] == []
    tried = other.post(f"/v1/payment-flags/{theirs['id']}/decide", {"decision": "fine"})
    assert tried.status_code == 404
    assert theirs["id"] in [flag["id"] for flag in flags(boss)]
