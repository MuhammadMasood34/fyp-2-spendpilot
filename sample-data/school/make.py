"""Generate the school's fictional documents and offline reader answers.

Run from the repository root with PYTHONPATH=apps/api python sample-data/school/make.py.
"""

import json
from pathlib import Path

from app.invoice_pdf import LEFT, RIGHT, _document, _Page

HERE = Path(__file__).parent
SCHOOL = "The Horizon School"


def money(value: int) -> str:
    return f"Rs {value:,}"


def receipt(
    name: str,
    number: int,
    vendor: str,
    issued_on: str,
    item: str,
    amount: int,
    *,
    printed_total: int | None = None,
    cash: bool = False,
    edited: bool = False,
) -> dict:
    invoice = f"HZ-2026-{number:03}"
    total = money(amount if printed_total is None else printed_total)
    total_evidence = f"Total PKR {total}"
    page = _Page()
    page.text(LEFT, 765, vendor, 19, bold=True)
    page.text(LEFT, 742, "Karachi, Pakistan", 11)
    page.right(RIGHT, 765, "SAMPLE", 11, bold=True)
    page.rule(725)
    page.text(LEFT, 700, f"{'Cash receipt' if cash else 'Invoice'} {invoice}", 13)
    page.text(LEFT, 679, f"Date {issued_on}", 11)
    page.text(LEFT, 649, f"Bill to: {SCHOOL}, Gulshan-e-Iqbal", 11)
    page.rule(624)
    page.text(LEFT, 600, item, 11)
    page.right(RIGHT, 600, money(amount), 11)
    page.rule(580)
    page.right(RIGHT - (17 if edited else 0), 550, total_evidence, 17 if edited else 13)
    page.text(LEFT, 506, "Paid in cash" if cash else "Payment by bank transfer", 10)
    page.text(LEFT, 455, "Fictional document for the SpendPilot demo.", 9)
    (HERE / name).write_bytes(_document([page]))
    evidence = {
        "vendor": vendor,
        "issued_on": f"Date {issued_on}",
        "currency": total_evidence,
        "total": total_evidence,
    }
    result = {
        "reading": {
            "kind": "receipt" if cash else "invoice",
            "vendor": vendor,
            "issued_on": issued_on,
            "currency": "PKR",
            "total": total,
            "tax": None,
            "invoice_number": invoice,
            "lines": [{"text": item, "amount": money(amount)}],
            "notes": [
                {"field": field, "evidence": words, "page": 1, "legible": "clear"}
                for field, words in evidence.items()
            ],
        }
    }
    if edited:
        result["look"] = {
            "fonts_differ": True,
            "spacing_uneven": False,
            "misaligned": True,
            "where": "The total at the bottom of the invoice",
        }
    return result


def proof(name: str, sender: str, on: str, amount: int, reference: str, purpose: str) -> dict:
    page = _Page()
    page.text(LEFT, 765, "Bank transfer confirmation", 19, bold=True)
    page.right(RIGHT, 765, "SAMPLE", 11, bold=True)
    page.rule(738)
    page.text(LEFT, 704, f"Amount PKR {money(amount)}", 15, bold=True)
    for y, words in zip(
        range(670, 535, -24),
        (
            f"Date: {on}",
            f"From: {sender}",
            f"To: {SCHOOL}",
            f"Reference: {reference}",
            f"Purpose: {purpose}",
        ),
    ):
        page.text(LEFT, y, words, 12)
    page.text(LEFT, 490, "Fictional document for the SpendPilot demo.", 9)
    (HERE / name).write_bytes(_document([page]))
    return {
        "reading": {
            "kind": "payment",
            "amount": money(amount),
            "currency": "PKR",
            "paid_on": on,
            "reference": reference,
            "sender": sender,
            "receiver": SCHOOL,
        }
    }


def main() -> None:
    rows = (
        (
            "desktops.pdf",
            "Tech Square Computers",
            "2026-12-10",
            "6 refurbished desktop PCs",
            180_000,
        ),
        ("ups.pdf", "Gulshan Power Systems", "2026-12-12", "UPS and backup battery", 55_000),
        (
            "network-installation.pdf",
            "Campus Cabling Services",
            "2026-12-15",
            "Network installation",
            25_000,
        ),
        (
            "science-equipment.pdf",
            "Gulshan Lab Supplies",
            "2026-12-08",
            "Microscope slides and lab kits",
            28_000,
        ),
        (
            "simulation-november.pdf",
            "Lab Simulations",
            "2026-11-04",
            "Science simulation subscription",
            16_000,
        ),
        (
            "simulation-december.pdf",
            "Lab Simulations",
            "2026-12-04",
            "Science simulation subscription",
            20_000,
        ),
        (
            "classroom-repairs.pdf",
            "Campus Maintenance Works",
            "2026-12-09",
            "Classroom door and ceiling repairs",
            37_500,
        ),
        (
            "projector-service.pdf",
            "Gulshan AV Workshop",
            "2026-12-17",
            "Classroom projector servicing",
            12_500,
        ),
    )
    answers = {name: receipt(name, number, *row) for number, (name, *row) in enumerate(rows, 1)}
    answers["exam-printing-cash.pdf"] = receipt(
        "exam-printing-cash.pdf",
        9,
        "Campus Copy Centre",
        "2026-12-11",
        "Exam paper printing",
        3_300,
        cash=True,
    )
    answers["science-total-mismatch.pdf"] = receipt(
        "science-total-mismatch.pdf",
        10,
        "Gulshan Lab Supplies",
        "2026-12-13",
        "Beakers and measuring cylinders",
        13_200,
        printed_total=14_800,
    )
    answers["electrical-total-edited.pdf"] = receipt(
        "electrical-total-edited.pdf",
        11,
        "Campus Electrical Works",
        "2026-12-11",
        "Replace classroom light fittings",
        11_000,
        printed_total=12_500,
        edited=True,
    )
    answers["lab-adapter-reimbursement.pdf"] = receipt(
        "lab-adapter-reimbursement.pdf",
        12,
        "Tech Square Accessories",
        "2026-12-12",
        "Display adapters for the computer lab",
        3_050,
        cash=True,
    )
    for name, sender, on, value, ref, purpose in (
        (
            "science-lab-paid.pdf",
            "Karachi Learning Foundation",
            "2026-12-04",
            16_000,
            "55120983",
            "Science lab sponsorship",
        ),
        (
            "science-lab-reused.pdf",
            "Karachi Learning Foundation",
            "2026-12-15",
            15_000,
            "55120983",
            "Science lab sponsorship",
        ),
        (
            "computer-lab-paid.pdf",
            "Horizon Alumni Association",
            "2026-12-18",
            260_000,
            "77310452",
            "Computer lab sponsorship",
        ),
        (
            "computer-lab-unverified.pdf",
            "Horizon Alumni Association",
            "2026-12-18",
            285_000,
            "77310482",
            "Computer lab sponsorship",
        ),
    ):
        answers[name] = proof(name, sender, on, value, ref, purpose)
    reimbursements = (
        (
            "reimbursement-lab-safety.pdf",
            "Karachi Lab Safety",
            "2026-12-14",
            "Safety goggles and gloves for the science lab",
            4_800,
        ),
        (
            "reimbursement-network-supplies.pdf",
            "Gulshan Network Supply",
            "2026-12-15",
            "Cat6 patch leads for the computer lab",
            2_750,
        ),
        (
            "reimbursement-exam-packets.pdf",
            "Campus Print Studio",
            "2026-12-16",
            "Exam packet binding and security envelopes",
            3_450,
        ),
        (
            "reimbursement-classroom-hardware.pdf",
            "NIPA Hardware Mart",
            "2026-12-17",
            "Classroom door latches and hinges",
            3_920,
        ),
        (
            "reimbursement-training-materials.pdf",
            "Gulshan Learning Press",
            "2026-12-18",
            "Teacher training workbooks",
            6_250,
        ),
        (
            "reimbursement-first-aid.pdf",
            "Gulshan Medical Supply",
            "2026-12-19",
            "First-aid cabinet supplies",
            5_160,
        ),
    )
    for number, (name, *row) in enumerate(reimbursements, 13):
        answers[name] = receipt(name, number, *row, cash=True)
    (HERE / "answers.json").write_text(json.dumps(answers, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
