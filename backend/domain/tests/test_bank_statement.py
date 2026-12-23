"""Reading statements (ADR 0034): never guess, never load a deposit twice, never lose one.

The files here are invented to exercise the reader. None is a real bank's format.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain import bank_statement as bs
from domain.bank_statement import DateOrder, KnownDeposit, RowKind, UnreadCode
from domain.errors import DomainError
from domain.sheet import FORMULA

D = Decimal
TODAY = date(2026, 12, 23)
DMY, MDY = DateOrder.DAY_FIRST, DateOrder.MONTH_FIRST

COLUMNS = {
    "date": "Date",
    "credit": "Credit",
    "debit": "Debit",
    "reference": "Ref",
    "description": "Details",
}
SPLIT = bs.validate_layout(COLUMNS, "dmy")
SIGNED = bs.validate_layout({"date": "Date", "amount": "Amount"}, "dmy")
MARKED = bs.validate_layout({"date": "Date", "amount": "Amount", "direction": "CR/DR"}, "dmy")


# --- amounts ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        (15000, "15000"),
        (15000.5, "15000.50"),
        (0.1 + 0.2, "0.30"),
        ("15,000.00", "15000"),
        ("1,234,567.5", "1234567.50"),
        ("15 000", "15000"),
        ("١٥٬٠٠٠٫٢٥", "15000.25"),
        ("SDG 15,000", "15000"),
        ("15,000 ج.س", "15000"),
        ("(500.00)", "-500"),
        ("-500", "-500"),
        ("500-", "-500"),
        ("−500", "-500"),
        ("+500", "500"),
        ("\u200f15,000\u200f", "15000"),
        ("0", "0"),
    ],
)
def test_amounts_as_statements_write_them(cell: Any, expected: str) -> None:
    assert bs.parse_amount(cell) == (D(expected), 0)


@pytest.mark.parametrize(("cell", "mark"), [("500 CR", 1), ("500.00DR", -1), ("٥٠٠ دائن", 1)])
def test_an_amount_may_say_which_way_it_went(cell: str, mark: int) -> None:
    assert bs.parse_amount(cell) == (D(500), mark)


@pytest.mark.parametrize("cell", [None, "", " ", "-", "--"])
def test_no_amount(cell: Any) -> None:
    assert bs.parse_amount(cell) is None


@pytest.mark.parametrize(
    "cell",
    [
        "12,50",
        "1.234",
        "5.000",
        "1.234,50",
        "1,23,456",
        "12.345",
        12.345,
        "abc",
        "5 x",
        "1e5",
        FORMULA,
        "=A1+B1",
        True,
        date(2026, 1, 1),
        float("inf"),
        "9" * 13,
        "9" * 27,
        10**12,
    ],
)
def test_an_amount_that_could_mean_two_things_is_not_read(cell: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        bs.parse_amount(cell)


@given(st.decimals(min_value=D("0.01"), max_value=D("99999999999.99"), places=2))
def test_every_written_form_of_an_amount_reads_the_same(value: Decimal) -> None:
    arabic = f"{value:,.2f}".translate(str.maketrans("0123456789,.", "٠١٢٣٤٥٦٧٨٩٬٫"))
    for form in (f"{value:.2f}", f"{value:,.2f}", arabic, value):
        assert bs.parse_amount(form) == (value, 0)


# --- dates -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cell", "order", "expected"),
    [
        ("03/04/2026", DMY, date(2026, 4, 3)),
        ("03/04/2026", MDY, date(2026, 3, 4)),
        ("2026-04-03", MDY, date(2026, 4, 3)),
        ("2026/04/03 14:05", DMY, date(2026, 4, 3)),
        ("03-04-26", DMY, date(2026, 4, 3)),
        ("3.4.2026", DMY, date(2026, 4, 3)),
        ("٠٣/٠٤/٢٠٢٦", DMY, date(2026, 4, 3)),
        ("03/04/2026 02:05:11 PM", DMY, date(2026, 4, 3)),
        ("03-Apr-2026", MDY, date(2026, 4, 3)),
        ("3 أبريل 2026", DMY, date(2026, 4, 3)),
        ("Apr 3, 2026", DMY, date(2026, 4, 3)),
        (datetime(2026, 4, 3, 23, 59), MDY, date(2026, 4, 3)),
        (date(2026, 4, 3), MDY, date(2026, 4, 3)),
        ("", DMY, None),
        (None, DMY, None),
    ],
)
def test_dates_follow_the_chosen_order(cell: Any, order: DateOrder, expected: date | None) -> None:
    assert bs.parse_date(cell, order) == expected


@pytest.mark.parametrize(
    "cell", ["25/13/2026", "31/02/2026", "Total", 46010, 46010.5, "1/1/1900", "10/10", FORMULA]
)
def test_what_is_not_a_date_is_not_read(cell: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        bs.parse_date(cell, DMY)


def test_the_order_is_suggested_only_when_the_file_proves_it() -> None:
    assert bs.detect_date_order(["03/04/2026", "25/04/2026"]) is DMY
    assert bs.detect_date_order(["03/04/2026", "04/25/2026"]) is MDY
    assert bs.detect_date_order(["03/04/2026", "05/06/2026"]) is None
    assert bs.detect_date_order(["25/04/2026", "04/25/2026"]) is None
    assert bs.detect_date_order(["2026-04-25", date(2026, 4, 25), None]) is None


# --- references ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cell", "text", "damaged"),
    [
        ("000123456", "000123456", False),
        ("'000123456", "'000123456", False),
        ('="000123456"', "000123456", False),
        (123456, "123456", False),
        (123456.0, "123456", False),
        ("123456.0", "123456", False),
        (123456789012345, "123456789012345", False),
        (1234567890123456, "1234567890123456", True),
        (1.2345678901234568e18, "1234567890123456800", True),
        ("1.23457E+11", "1.23457E+11", True),
        ("1.23456789012E+11", "123456789012", False),
        ("1.2345678901234567E+16", "1.2345678901234567E+16", True),
        (date(2026, 5, 12), "2026-05-12", True),
        ("FT-12 345", "FT-12 345", False),
        (None, "", False),
        (FORMULA, "", False),
    ],
)
def test_references_excel_changed_are_told_apart(cell: Any, text: str, damaged: bool) -> None:
    assert bs.read_reference(cell) == (text, damaged)


def test_a_damaged_reference_never_matches() -> None:
    moved = bs.Movement(TODAY, D(1), reference="1234567890123456800", reference_damaged=True)
    assert moved.reference_norm == ""


def test_leading_zeros_do_not_separate_two_numbers() -> None:
    assert bs.match_key("000123456") == bs.match_key("123456") == "123456"
    assert bs.match_key("FT00123") == "FT00123"
    assert bs.match_key("0000") == ""


# --- header and layout -----------------------------------------------------------------------


def test_the_header_row_is_found_below_a_title_block() -> None:
    rows: list[list[Any]] = [
        ["Statement of account"],
        ["Account", "123"],
        [],
        ["No", "Date", "Details", "Debit", "Credit", "Ref", "Balance"],
        [1, "01/12/2026", "x", None, 5, "A1", 5],
    ]
    index, positions = bs.find_header(rows, SPLIT)
    assert index == 3
    assert positions == {"date": 1, "description": 2, "debit": 3, "credit": 4, "reference": 5}
    assert bs.suggest_header(rows) == 3


def test_a_file_without_the_columns_says_which() -> None:
    with pytest.raises(DomainError) as err:
        bs.find_header([["Date", "Credit"], ["01/12/2026", 5]], SPLIT)
    assert err.value.code == "BANK_STATEMENT_COLUMNS_MISSING"
    assert err.value.details["missing"] == ["Debit", "Ref", "Details"]


def test_repeated_and_blank_headers_get_names_of_their_own() -> None:
    assert bs.column_names(["Date", "Amount", None, "amount ", "", None]) == [
        "Date",
        "Amount",
        "#3",
        "amount (2)",
    ]


def test_arabic_and_english_headers_are_suggested() -> None:
    arabic = bs.column_names(["التاريخ", "البيان", "رقم العمليه", "مدين", "دائن", "الرصيد"])
    assert bs.suggest_columns(arabic) == {
        "date": "التاريخ",
        "description": "البيان",
        "reference": "رقم العمليه",
        "debit": "مدين",
        "credit": "دائن",
    }
    single = bs.suggest_columns(["Value Date", "Amount", "DR/CR", "Narration"])
    assert single == {
        "date": "Value Date",
        "amount": "Amount",
        "direction": "DR/CR",
        "description": "Narration",
    }


@pytest.mark.parametrize(
    ("columns", "order", "problem"),
    [
        ({"credit": "C"}, "dmy", "date_missing"),
        ({"date": "D"}, "dmy", "amount_missing"),
        ({"date": "D", "debit": "B"}, "dmy", "amount_missing"),
        ({"date": "D", "credit": "C", "amount": "A"}, "dmy", "amount_twice"),
        ({"date": "D", "credit": "C", "direction": "T"}, "dmy", "direction_without_amount"),
        ({"date": "D", "credit": "d "}, "dmy", "column_twice"),
        ({"date": "D", "credit": "C"}, "", "date_order_missing"),
    ],
)
def test_a_layout_that_cannot_be_read_is_refused(
    columns: dict[str, str], order: str, problem: str
) -> None:
    with pytest.raises(DomainError) as err:
        bs.validate_layout(columns, order)
    assert (err.value.code, err.value.details["problem"]) == (
        "BANK_STATEMENT_LAYOUT_INVALID",
        problem,
    )


# --- rows ------------------------------------------------------------------------------------


def _split(day: Any, credit: Any = None, debit: Any = None, **more: Any) -> bs.ParsedRow:
    cells = {"date": day, "credit": credit, "debit": debit, **more}
    return bs.parse_row(cells, SPLIT, today=TODAY)


def test_only_money_in_becomes_a_movement() -> None:
    row = _split("01/12/2026", "5,000", None, reference=77, description="=x  transfer\n from A")
    assert row.kind is RowKind.INCOMING
    assert row.movement is not None
    assert (row.movement.amount, row.movement.reference) == (D(5000), "77")
    assert row.movement.description == "=x transfer from A"
    out = _split("01/12/2026", None, "5,000", description="salary of somebody")
    assert (out.kind, out.movement, out.booked_on) == (RowKind.OUTGOING, None, date(2026, 12, 1))
    # The other column written as 0.00 or "-", a debit written as a negative, a reversal.
    assert _split("01/12/2026", "5,000", "0.00").kind is RowKind.INCOMING
    assert _split("01/12/2026", "-", "-5,000").kind is RowKind.OUTGOING
    assert _split("01/12/2026", "-5,000", "").kind is RowKind.OUTGOING


def test_rows_that_move_nothing_are_ignored() -> None:
    assert _split(None).kind is RowKind.IGNORED
    assert _split("Date", "Credit", "Debit").kind is RowKind.IGNORED
    assert _split("01/12/2026", description="Opening balance").kind is RowKind.IGNORED
    assert _split("01/12/2026", "0.00", "0.00").kind is RowKind.IGNORED


@pytest.mark.parametrize(
    ("day", "credit", "debit", "code"),
    [
        (None, 5, None, UnreadCode.NO_DATE),
        ("Total", 5, None, UnreadCode.DATE_UNREADABLE),
        ("24/12/2026", 5, None, UnreadCode.DATE_IN_FUTURE),
        ("01/12/2026", "12,50", None, UnreadCode.AMOUNT_UNREADABLE),
        ("01/12/2026", 5, 5, UnreadCode.BOTH_WAYS),
        ("01/12/2026", FORMULA, None, UnreadCode.FORMULA),
        ("=TODAY()", 5, None, UnreadCode.FORMULA),
    ],
)
def test_a_row_that_may_be_a_deposit_is_reported_never_dropped(
    day: Any, credit: Any, debit: Any, code: UnreadCode
) -> None:
    row = _split(day, credit, debit)
    assert (row.kind, row.unread) == (RowKind.UNREAD, code)


def test_one_signed_amount_and_a_direction_column() -> None:
    def signed(amount: Any) -> RowKind:
        return bs.parse_row({"date": "01/12/2026", "amount": amount}, SIGNED, today=TODAY).kind

    assert signed("500") is RowKind.INCOMING
    assert signed("-500") is RowKind.OUTGOING
    assert signed("500 DR") is RowKind.OUTGOING

    def marked(amount: Any, word: Any) -> bs.ParsedRow:
        cells = {"date": "01/12/2026", "amount": amount, "direction": word}
        return bs.parse_row(cells, MARKED, today=TODAY)

    assert marked(500, "CR").kind is RowKind.INCOMING
    assert marked(500, "مدين").kind is RowKind.OUTGOING
    for word in ("", "Transfer", None):
        assert marked(500, word).unread is UnreadCode.DIRECTION_UNREADABLE
    assert marked("500 CR", "DR").unread is UnreadCode.DIRECTION_UNREADABLE


@given(st.dictionaries(st.sampled_from(bs.ROLES), st.one_of(st.text(), st.floats(), st.none())))
def test_no_cell_breaks_the_reader(cells: dict[str, Any]) -> None:
    for layout in (SPLIT, SIGNED, MARKED):
        mine = {r: v for r, v in cells.items() if r in layout.columns}
        row = bs.parse_row(mine, layout, today=TODAY)
        assert (row.movement is not None) == (row.kind is RowKind.INCOMING)
        if row.movement is not None:
            assert row.movement.amount > 0
            assert row.movement.booked_on <= TODAY


def test_text_is_printable_and_bounded() -> None:
    assert bs.clean_text("a\x00b\u202ec\ud800  d\te") == "abc d e"
    assert len(bs.clean_text("x" * 5000, 500)) == 500


def test_the_period_holds_every_movement() -> None:
    first, last = date(2026, 12, 1), date(2026, 12, 20)
    bs.check_period(first, last, [first, last], today=TODAY)
    bs.check_period(first, last, [], today=TODAY)
    for a, b, days in [
        (last, first, []),
        (first, date(2026, 12, 24), []),
        (first, last, [date(2026, 11, 30)]),
        (first, last, [date(2026, 12, 21)]),
        (date(2016, 12, 1), last, []),
    ]:
        with pytest.raises(DomainError) as err:
            bs.check_period(a, b, days, today=TODAY)
        assert err.value.code == "BANK_STATEMENT_PERIOD_INVALID"


# --- the same deposit again ------------------------------------------------------------------

DAY = date(2026, 12, 1)


def _known(ref: str = "", detail: str = "", amount: int = 5, day: date = DAY) -> KnownDeposit:
    return KnownDeposit(day, D(amount), ref, detail)


deposits = st.lists(
    st.builds(
        _known,
        st.sampled_from(["", "A1234", "B1234", "0077", "77"]),
        st.sampled_from(["", "ali", "sara"]),
        st.sampled_from([5, 6]),
        st.sampled_from([DAY, TODAY]),
    ),
    max_size=8,
)


@given(deposits, st.randoms(use_true_random=False))
def test_the_same_rows_again_add_nothing_in_any_order(rows: list[KnownDeposit], rnd: Any) -> None:
    again = list(rows)
    rnd.shuffle(again)
    answer = bs.pair_with_known(rows, again)
    assert None not in answer
    assert len(set(answer)) == len(rows)


@given(deposits, deposits)
def test_an_overlap_never_loses_nor_reuses_a_deposit(
    known: list[KnownDeposit], extra: list[KnownDeposit]
) -> None:
    answer = bs.pair_with_known(known, extra)
    used = [i for i in answer if i is not None]
    assert len(used) == len(set(used))
    for row, index in zip(extra, answer, strict=True):
        if index is not None:
            k = known[index]
            assert (k.booked_on, k.amount) == (row.booked_on, row.amount)
            a, b = bs.match_key(k.reference_norm), bs.match_key(row.reference_norm)
            assert not (a and b) or a == b


def test_two_genuine_twins_survive_and_stay_two() -> None:
    twin = _known("", "transfer")
    assert bs.pair_with_known([], [twin, twin]) == [None, None]
    assert bs.pair_with_known([twin], [twin, twin]) == [0, None]  # the evening's second one
    assert bs.pair_with_known([twin, twin], [twin, twin]) == [0, 1]
    assert bs.pair_with_known([twin, twin], [twin]) == [0]


def test_what_separates_two_deposits_of_one_day_and_amount() -> None:
    assert bs.pair_with_known([_known("A1234", "x")], [_known("B1234", "x")]) == [None]
    assert bs.pair_with_known([_known("", "ali")], [_known("", "sara")]) == [None]
    # The reference decides over the description, and a missing one leaves it to the text.
    assert bs.pair_with_known([_known("A1234", "x")], [_known("A1234", "y")]) == [0]
    assert bs.pair_with_known([_known("A1234", "x")], [_known("", "x")]) == [0]
    assert bs.pair_with_known([_known("0077", "x")], [_known("77", "x")]) == [0]
