"""Bank files as banks really write them."""

from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.statement import (
    DateOrder,
    Mapping,
    MoneyOut,
    Problem,
    Question,
    ReadStatement,
    UnreadableStatement,
    read_statement,
    readings,
    suggest,
    table_of,
)

TODAY = date(2026, 12, 17)
SAMPLE = Path(__file__).parents[4] / "sample-data" / "bank-statement.csv"


def read(text: str | bytes, today: date = TODAY, **answers: object) -> ReadStatement:
    table = table_of(text.encode() if isinstance(text, str) else text)
    mapping = suggest(table)
    from dataclasses import replace

    return read_statement(table, replace(mapping, **answers), today)  # type: ignore[arg-type]


def test_the_sample_statement() -> None:
    result = read(SAMPLE.read_bytes())
    assert result.questions == ()
    assert result.mapping.date_order is DateOrder.DAY_FIRST
    assert len(result.rows) == 14
    assert result.bad == ()
    assert result.rows[0].posted_on == date(2026, 11, 4)
    assert result.rows[0].amount_minor == 2087600
    refund = next(row for row in result.rows if "REFUND" in row.description)
    assert refund.amount_minor == -703800


def test_lines_above_the_header_and_commas_in_amounts() -> None:
    result = read(
        "Account title,NORTHSTAR LABS\n"
        "Account number,0123\n"
        "Period,01/12/2026 to 31/12/2026\n"
        "\n"
        "Txn Date,Value Date,Particulars,Cheque No,Withdrawal,Deposit,Balance\n"
        '13/12/2026,13/12/2026,ZIPWAY RIDES,,"1,23,456.50",,"9,00,000.00"\n'
        '14/12/2026,14/12/2026,REFUND,,0.00,"Rs 1,200",\n'
        ",,Closing balance,,,,900\n"
    )
    assert result.mapping.header_row == 4
    assert [(row.line, row.amount_minor) for row in result.rows] == [(6, 12345650), (7, -120000)]
    assert [(row.line, row.problem) for row in result.bad] == [(8, Problem.NO_DATE)]


def test_one_signed_amount_column_asks_which_sign_is_money_out() -> None:
    text = "Date,Description,Amount\n2026-12-13,SHOP,-500.00\n2026-12-14,SALARY BACK,200.00\n"
    assert read(text).questions == (Question.MONEY_OUT,)
    minus = read(text, money_out=MoneyOut.MINUS)
    assert [row.amount_minor for row in minus.rows] == [50000, -20000]
    plus = read(text, money_out=MoneyOut.PLUS)
    assert [row.amount_minor for row in plus.rows] == [-50000, 20000]


def test_dr_and_cr_need_no_question() -> None:
    result = read("Date,Details,Amount\n13/12/2026,SHOP,500.00 Dr\n13/12/2026,BACK,200.00 Cr\n")
    assert result.questions == ()
    assert [row.amount_minor for row in result.rows] == [50000, -20000]


def test_dr_and_cr_in_a_column_of_their_own() -> None:
    result = read(
        "Date,Details,Amount,Dr/Cr\n13/12/2026,SHOP,500.00,DR\n13/12/2026,BACK,200.00,CR\n"
    )
    assert result.questions == ()
    assert result.mapping.sign == 3
    assert [row.amount_minor for row in result.rows] == [50000, -20000]


def test_a_dr_cr_column_is_found_by_what_it_holds() -> None:
    """Its title can be anything. Every filled cell saying D, C, DR or CR is what counts."""
    result = read("Date,Type,Details,Amount\n13/12/2026,d,SHOP,500.00\n13/12/2026,C,BACK,-200.00\n")
    assert result.questions == ()
    assert result.mapping.sign == 1
    assert [row.amount_minor for row in result.rows] == [50000, -20000]


def test_a_missing_dr_or_cr_is_not_guessed() -> None:
    result = read("Date,Details,Amount,Dr/Cr\n13/12/2026,SHOP,500.00,DR\n13/12/2026,ODD,200.00,\n")
    assert [row.amount_minor for row in result.rows] == [50000]
    assert [(row.line, row.problem) for row in result.bad] == [(3, Problem.UNCLEAR_AMOUNT)]


def test_a_column_of_words_is_not_a_dr_cr_column() -> None:
    text = "Date,Details,Amount,Note\n2026-12-13,SHOP,-500.00,card\n2026-12-14,BACK,200.00,\n"
    result = read(text)
    assert result.mapping.sign is None
    assert result.questions == (Question.MONEY_OUT,)


def test_debits_written_with_a_minus_are_still_money_out() -> None:
    result = read("Date,Details,Debit,Credit\n13/12/2026,SHOP,-500.00,\n13/12/2026,BACK,,200\n")
    assert [row.amount_minor for row in result.rows] == [50000, -20000]


# Dates


def statement(*days: str) -> str:
    return "Date,Description,Debit,Credit\n" + "".join(f"{day},SHOP,10,\n" for day in days)


def test_a_date_that_could_mean_two_days_is_asked_about() -> None:
    result = read(statement("04/12/2026", "05/12/2026"))
    assert result.questions == (Question.DATE_ORDER,)
    assert result.rows == ()
    assert result.date_choice
    assert result.date_choice.text == "04/12/2026"
    assert result.date_choice.day_first == date(2026, 12, 4)
    assert result.date_choice.month_first == date(2026, 4, 12)
    chosen = read(statement("04/12/2026"), date_order=DateOrder.MONTH_FIRST)
    assert chosen.rows[0].posted_on == date(2026, 4, 12)


@pytest.mark.parametrize(
    ("days", "order", "first"),
    [
        (("04/12/2026", "13/12/2026"), DateOrder.DAY_FIRST, date(2026, 12, 4)),
        (("04/12/2026", "12/13/2026"), DateOrder.MONTH_FIRST, date(2026, 4, 12)),
    ],
)
def test_one_clear_date_settles_its_column(
    days: tuple[str, ...], order: DateOrder, first: date
) -> None:
    result = read(statement(*days))
    assert result.questions == ()
    assert result.mapping.date_order is order
    assert result.rows[0].posted_on == first
    # The file itself outranks an answer that cannot be right.
    wrong = DateOrder.MONTH_FIRST if order is DateOrder.DAY_FIRST else DateOrder.DAY_FIRST
    assert read(statement(*days), date_order=wrong).rows[0].posted_on == first


def test_the_same_day_and_month_is_not_a_question() -> None:
    assert read(statement("05/05/2026")).questions == ()


def test_dates_that_contradict_each_other() -> None:
    result = read(statement("13/12/2026", "14/12/2026", "12/15/2026"))
    assert result.dates_disagree
    assert [row.line for row in result.rows] == [2, 3]
    assert [row.problem for row in result.bad] == [Problem.UNCLEAR_DATE]
    # With a date that fits both, nobody can tell, so a person is asked.
    mixed = read(statement("13/12/2026", "12/15/2026", "04/12/2026"))
    assert mixed.questions == (Question.DATE_ORDER,)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-04", date(2026, 12, 4)),
        ("4 Dec 2026", date(2026, 12, 4)),
        ("04-DEC-26", date(2026, 12, 4)),
        ("Dec 4, 2026", date(2026, 12, 4)),
        ("13/12/26", date(2026, 12, 13)),
        ("13/12/2026 14:05:11", date(2026, 12, 13)),
        ("31/02/2026", None),
        ("pending", None),
    ],
)
def test_ways_to_write_a_date(text: str, expected: date | None) -> None:
    assert readings(text)[0] == expected


# Rows that cannot be read


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        (",SHOP,10,", Problem.NO_DATE),
        ("Total,,10,", Problem.NO_DATE),
        ("31/02/2026,SHOP,10,", Problem.UNCLEAR_DATE),
        ("25/12/2026,SHOP,10,", Problem.FUTURE_DATE),
        ("13/12/2026,,10,", Problem.NO_DESCRIPTION),
        ("13/12/2026,SHOP,,", Problem.NO_AMOUNT),
        ("13/12/2026,SHOP,0.00,0.00", Problem.NO_AMOUNT),
        ('13/12/2026,SHOP,"12,50",', Problem.UNCLEAR_AMOUNT),
        ("13/12/2026,SHOP,10,20", Problem.TWO_AMOUNTS),
    ],
)
def test_a_row_that_cannot_be_read_says_why_and_stops_nothing(row: str, problem: Problem) -> None:
    result = read(f"{statement('13/12/2026')}{row}\n13/12/2026,LAST,30,\n")
    assert [(bad.line, bad.problem) for bad in result.bad] == [(3, problem)]
    assert [good.amount_minor for good in result.rows] == [1000, 3000]


def test_card_numbers_are_masked() -> None:
    card = "4111111111111111"
    result = read(f"{statement()}13/12/2026,POS {card} SHOP,10,\n,{card},,\n")
    assert "4111111111" not in result.rows[0].description
    assert "4111111111" not in result.bad[0].text


# Files


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
@pytest.mark.parametrize("mark", [",", ";", "\t", "|"])
def test_encodings_and_separators(encoding: str, mark: str) -> None:
    text = "Date,Description,Debit,Credit\n13/12/2026,CAFÉ,10,\n".replace(",", mark)
    assert read(text.encode(encoding)).rows[0].description == "CAFÉ"


@pytest.mark.parametrize(
    "content",
    [b"", b"   \n", b"%PDF-1.7\n just text", b"PK\x03\x04\x00\x00 excel", b"hello\nthere"],
)
def test_files_that_are_not_statements(content: bytes) -> None:
    with pytest.raises(UnreadableStatement):
        table_of(content)


def test_titles_nobody_knows_are_asked_about() -> None:
    result = read("A,B,C\n13/12/2026,SHOP,10\n")
    assert result.questions == (Question.COLUMNS,)
    table = table_of(b"A,B,C\n13/12/2026,SHOP,10\n")
    told = Mapping(0, date=0, description=1, amount=2, money_out=MoneyOut.PLUS)
    assert read_statement(table, told, TODAY).rows[0].amount_minor == 1000


def test_a_header_seen_before_brings_its_answers() -> None:
    old = Mapping(
        0, date=0, description=1, amount=2, money_out=MoneyOut.PLUS, date_order=DateOrder.DAY_FIRST
    )
    table = table_of(b"My bank,,\nA,B,C\n04/12/2026,SHOP,10\n")
    mapping = suggest(table, (old, ["A", "B", "C"]))
    assert mapping.header_row == 1
    result = read_statement(table, mapping, TODAY)
    assert result.rows[0].posted_on == date(2026, 12, 4)
    assert result.date_choice, "it still says that the dates could be read two ways"
    other = suggest(table_of(b"X,Y,Z\n04/12/2026,SHOP,10\n"), (old, ["A", "B", "C"]))
    assert other.money_out is None


# Fingerprints


def test_two_identical_real_charges_both_stay_and_an_overlap_adds_nothing() -> None:
    first = read(statement("13/12/2026", "13/12/2026"))
    again = read(statement("13/12/2026", "13/12/2026", "13/12/2026", "14/12/2026"))
    one = [row.fingerprint for row in first.rows]
    two = [row.fingerprint for row in again.rows]
    assert len(set(one)) == 2
    assert set(one) < set(two)
    assert len(set(two)) == 4


@given(
    st.lists(
        st.tuples(
            st.dates(date(2026, 1, 1), TODAY),
            st.sampled_from(["SHOP", "RIDE", "CAFE"]),
            st.integers(1, 10**9),
        ),
        min_size=1,
        max_size=20,
    )
)
def test_what_is_written_is_read_back_exactly(charges: list[tuple[date, str, int]]) -> None:
    text = "Date,Description,Debit,Credit\n" + "".join(
        f"{day.isoformat()},{name},{minor // 100}.{minor % 100:02},\n"
        for day, name, minor in charges
    )
    result = read(text)
    assert [(r.posted_on, r.description, r.amount_minor) for r in result.rows] == charges
    assert len({row.fingerprint for row in result.rows}) == len(charges)
