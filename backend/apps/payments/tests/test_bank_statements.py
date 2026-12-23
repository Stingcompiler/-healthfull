"""Loading and matching bank statements (FEATURES 6.10, ADR 0034).

What must never happen: money confirmed without the confirmation service, one row confirming
two payments, a deposit loaded twice or lost, a transfer called missing on a day no statement
covers, and other people's names reaching a log or a user without the permission.
"""

from __future__ import annotations

import io
import threading
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connections, transaction
from django.utils import timezone

from api.errors import PermissionRequired
from apps.catalog.tests.seeding import restore_reference_data
from apps.core.models import Policy, User
from apps.ledger.models import JournalEntry
from apps.orders import services as orders
from apps.payments import services as pay
from apps.payments import statement_queries as sq
from apps.payments import statements as st
from apps.payments.models import (
    Bank,
    BankDeposit,
    BankMatch,
    BankStatement,
    BankStatementLayout,
    BankStatementRow,
    CashHandover,
    Payment,
)
from apps.payments.tests import api_kit as kit
from apps.payments.tests import fin
from apps.payments.tests import statement_kit as sk
from apps.payments.tests.statement_kit import row
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db

ACCOUNTANT_NOTE = "Checked on the June statement"


@pytest.fixture(autouse=True)
def _seed() -> None:
    restore_reference_data()
    fin.seed()


@pytest.fixture
def cashier() -> User:
    return fin.staff("cashier")


@pytest.fixture
def accountant() -> User:
    return fin.staff("accountant")


def refused(code: str, call: Any) -> dict[str, Any]:
    with pytest.raises(DomainError) as err:
        call()
    assert err.value.code == code
    return err.value.details


def listed(which: str, viewer: User, bank: Bank | None = None) -> list[dict[str, Any]]:
    items = sq.matches(bank or sk.bok(), which, viewer=viewer, page=1, page_size=100)["items"]
    return list(items)


def numbers(which: str, viewer: User) -> list[str]:
    return [i["payment"]["number"] for i in listed(which, viewer)]


# --- reading files ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["utf-8", "cp1256", "semicolon", "xlsx"])
def test_an_arabic_file_under_a_title_block(kind: str, accountant: User) -> None:
    rows: list[list[Any]] = [
        ["كشف حساب", "", "", ""],
        ["الفترة", "من 01/06/2026", "", ""],
        [],
        ["التاريخ", "البيان", "رقم العملية", "دائن"],
        ["05/06/2026", "حوالة من أحمد", "٠٠١٢٣٤٥٦", "١٥٬٠٠٠٫٥٠"],
        ["الإجمالي", "", "", "15000.50"],
    ]
    if kind == "cp1256":  # the code page has no Arabic-Indic digits
        rows[4] = ["05/06/2026", "حوالة من أحمد", "00123456", "15,000.50"]
    content = {
        "utf-8": lambda: sk.as_csv(rows, encoding="utf-8-sig"),
        "cp1256": lambda: sk.as_csv(rows, encoding="cp1256"),
        "semicolon": lambda: sk.as_csv(rows, delimiter=";"),
        "xlsx": lambda: sk.as_xlsx(rows),
    }[kind]()
    name = "k.xlsx" if kind == "xlsx" else "k.csv"
    seen = st.inspect(sk.bok(), filename=name, content=content, actor=accountant)
    assert seen["header_row"] == 4
    assert seen["layout"]["saved"] is False
    columns = seen["layout"]["columns"]
    assert columns == {
        "date": "التاريخ",
        "description": "البيان",
        "reference": "رقم العملية",
        "credit": "دائن",
    }
    statement = sk.load(accountant, content=content, filename=name, columns=columns)
    assert (statement.incoming_rows, statement.new_rows) == (1, 1)
    assert statement.unread_rows == [{"row_no": 6, "code": "DATE_UNREADABLE"}]
    deposit = BankDeposit.objects.get()
    assert (deposit.amount, deposit.booked_on) == (D("15000.50"), date(2026, 6, 5))
    assert deposit.reference_norm == "00123456"
    assert deposit.description == "حوالة من أحمد"


def test_the_layout_is_saved_for_the_bank_and_offered_again(accountant: User) -> None:
    sk.load(accountant, row())
    again = sk.as_csv([["title"], ["No", *sk.HEADER], [1, *row()]])
    seen = st.inspect(sk.bok(), filename="b.csv", content=again, actor=accountant)
    assert seen["layout"] == {"columns": sk.COLUMNS, "date_order": "dmy", "saved": True}
    assert seen["header_row"] == 2
    # Another bank has its own, and a file without these columns falls back to a guess.
    other = Bank.objects.get(code="FAISAL")
    assert (
        st.inspect(other, filename="b.csv", content=again, actor=accountant)["layout"]["saved"]
        is False
    )
    strange = sk.as_csv([["Value Date", "Amount"], ["13/06/2026", "5"]])
    seen = st.inspect(sk.bok(), filename="b.csv", content=strange, actor=accountant)
    assert seen["layout"]["saved"] is False
    assert seen["layout"]["date_order"] is None  # never chosen for the person
    assert seen["columns"][0]["date_order"] == "dmy"
    sk.load(accountant, row(), date_order="dmy")
    assert BankStatementLayout.objects.count() == 1


def test_the_day_month_choice_decides(accountant: User) -> None:
    sk.load(accountant, row(day="06/05/2026"), date_order="mdy")
    assert BankDeposit.objects.get().booked_on == date(2026, 6, 5)


def test_outgoing_rows_are_counted_and_never_stored(accountant: User) -> None:
    out = ["06/06/2026", "Salary of Somebody", "FT100001", "15,000.00", "", "1"]
    statement = sk.load(accountant, row(), out)
    assert (statement.incoming_rows, statement.outgoing_rows) == (1, 1)
    assert BankDeposit.objects.count() == 1


def test_files_that_are_not_statements(accountant: User) -> None:
    def load(content: bytes, name: str) -> Any:
        return lambda: sk.load(accountant, content=content, filename=name)

    good = sk.as_xlsx([sk.HEADER, row()])
    refused("IMPORT_FILE_INVALID", load(b"MZ\x00\x01", "a.csv"))
    refused("IMPORT_FILE_INVALID", load(b"not a zip", "a.xlsx"))
    refused("IMPORT_FILE_INVALID", load(b"x", "a.pdf"))
    refused("IMPORT_FILE_INVALID", load(good[: len(good) // 2], "a.xlsx"))
    refused("IMPORT_NO_ROWS", load(b"\n\n", "a.csv"))
    refused("IMPORT_FILE_TOO_LARGE", load(b"x" * (st.MAX_FILE_BYTES + 1), "a.csv"))
    refused("BANK_STATEMENT_COLUMNS_MISSING", load(sk.as_csv([["Date"], ["5"]]), "a.csv"))
    only_totals = sk.as_csv([sk.HEADER, row(day="Total")])
    refused("BANK_STATEMENT_NO_MOVEMENTS", load(only_totals, "a.csv"))
    # A sound zip whose sheet is broken XML, and one that unpacks to too much.
    for part, code in ((b"<worksheet><sheetData><row", "IMPORT_FILE_INVALID"),):
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(good)) as src, zipfile.ZipFile(out, "w") as dst:
            for info in src.infolist():
                broken = info.filename == "xl/worksheets/sheet1.xml"
                dst.writestr(info.filename, part if broken else src.read(info.filename))
        refused(code, load(out.getvalue(), "a.xlsx"))
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (61 * 2**20))
    refused("IMPORT_FILE_TOO_LARGE", load(bomb.getvalue(), "a.xlsx"))
    assert not BankStatement.objects.exists()


def test_a_statement_has_a_row_limit(accountant: User, monkeypatch: Any) -> None:
    monkeypatch.setattr(st, "MAX_ROWS", 3)
    rows = [row(ref=f"FT{i}00000") for i in range(4)]
    assert refused("IMPORT_TOO_MANY_ROWS", lambda: sk.load(accountant, *rows))["limit"] == 3
    monkeypatch.setattr(st, "_MAX_SCANNED", 5)
    far = sk.as_csv([sk.HEADER, *[[]] * 10, row()])
    refused("IMPORT_TOO_MANY_ROWS", lambda: sk.load(accountant, content=far))


def test_the_period_must_hold_the_movements(accountant: User) -> None:
    for period in [
        (date(2026, 6, 6), sk.LAST),
        (sk.FIRST, date(2026, 6, 4)),
        (sk.FIRST, timezone.localdate() + timedelta(days=1)),
    ]:
        refused(
            "BANK_STATEMENT_PERIOD_INVALID", lambda p=period: sk.load(accountant, row(), period=p)
        )


def test_a_preview_stores_nothing(accountant: User) -> None:
    sk.load(accountant, row())
    before = BankDeposit.objects.count()
    content = sk.as_csv(
        [sk.HEADER, row(), row(ref="1.23457E+11"), row(day="Total"), row(ref="", text="")]
    )
    seen = st.preview(
        sk.bok(),
        filename="b.csv",
        content=content,
        columns=sk.COLUMNS,
        date_order="dmy",
        actor=accountant,
    )
    assert (seen["incoming_rows"], seen["new_rows"], seen["incoming_total"]) == (3, 2, "45000.00")
    assert (seen["damaged_references"], seen["without_reference"]) == (1, 1)
    assert seen["unread_rows"] == [{"row_no": 4, "code": "DATE_UNREADABLE"}]
    assert (seen["first_day"], seen["last_day"]) == (date(2026, 6, 5), date(2026, 6, 5))
    assert BankDeposit.objects.count() == before


# --- loading twice ---------------------------------------------------------------------------


def test_loading_the_same_file_again_adds_nothing(accountant: User) -> None:
    rows = [row(), row(), row(ref="FT100002"), row(ref="", text="from Ali")]
    first = sk.load(accountant, *rows)
    assert (first.incoming_rows, first.new_rows) == (4, 4)  # the two twins are both kept
    for content, name in [
        (sk.as_csv([sk.HEADER, *rows]), "again.csv"),
        (sk.as_csv([sk.HEADER, *reversed(rows)], delimiter=";"), "sorted.csv"),
        (sk.as_xlsx([sk.HEADER, *rows]), "again.xlsx"),
    ]:
        again = sk.load(accountant, content=content, filename=name)
        assert (again.incoming_rows, again.new_rows) == (4, 0)
    assert BankDeposit.objects.count() == 4


def test_an_overlapping_period_adds_only_what_is_new(accountant: User) -> None:
    sk.load(accountant, row(), row(day="06/06/2026"))
    # Loaded again after a second, identical-looking deposit of the 6th.
    later = sk.load(accountant, row(day="06/06/2026"), row(day="06/06/2026"), row(day="07/06/2026"))
    assert (later.incoming_rows, later.new_rows) == (3, 2)
    assert BankDeposit.objects.count() == 4
    twins = BankDeposit.objects.filter(booked_on=date(2026, 6, 6))
    assert sorted(twins.values_list("occurrence", flat=True)) == [1, 2]


def test_another_bank_has_its_own_deposits(accountant: User) -> None:
    sk.load(accountant, row())
    other = sk.load(accountant, row(), bank=Bank.objects.get(code="FAISAL"))
    assert other.new_rows == 1


def test_a_statement_loaded_by_mistake_is_taken_back(accountant: User, cashier: User) -> None:
    keep = sk.load(accountant, row())
    wrong = sk.load(accountant, row(), row(ref="FT100002"))
    refused("REASON_REQUIRED", lambda: st.remove_statement(wrong.pk, actor=accountant, reason=" "))
    st.remove_statement(wrong.pk, actor=accountant, reason="Wrong columns")
    # The deposit both files hold stays; the one only this file brought goes.
    assert [d.reference for d in BankDeposit.objects.all()] == ["FT100001"]
    wrong.refresh_from_db()
    assert (wrong.removed_by, wrong.remove_reason) == (accountant, "Wrong columns")
    refused(
        "BANK_STATEMENT_REMOVED",
        lambda: st.remove_statement(wrong.pk, actor=accountant, reason="x"),
    )
    assert len(st.coverage(sk.bok()).periods) == 1
    # Not once it confirmed a payment.
    p = sk.transfer(cashier)
    st.confirm_with_deposit(p.pk, BankDeposit.objects.get().pk, actor=accountant, note="seen")
    details = refused(
        "BANK_STATEMENT_IN_USE", lambda: st.remove_statement(keep.pk, actor=accountant, reason="x")
    )
    assert details["payments"] == 1
    # The same file may be loaded again after a removal.
    assert sk.load(accountant, row(), row(ref="FT100002")).new_rows == 1


# --- lists -----------------------------------------------------------------------------------


def test_loading_changes_no_payment_and_no_ledger(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    entries = JournalEntry.objects.count()
    sk.load(accountant, row())
    p.refresh_from_db()
    assert p.verification == "pending"
    assert JournalEntry.objects.count() == entries
    assert not BankMatch.objects.exists()


def test_each_claim_lands_in_the_list_of_its_next_step(accountant: User, cashier: User) -> None:
    exact = sk.transfer(cashier, "FT-100 001")
    in_text = sk.transfer(cashier, "200002")
    zeros = sk.transfer(cashier, "000300003")
    amount = sk.transfer(cashier, "FT400004")
    weak = sk.transfer(cashier, "FT500005", "700")
    missing = sk.transfer(cashier, "FT600006", "999")
    edge = sk.transfer(cashier, "FT700007", "998", date(2026, 6, 10))
    outside = sk.transfer(cashier, "FT800008", "997", date(2026, 6, 11))
    card = sk.transfer(cashier, "FT900009", "996", method="card")
    sk.load(
        accountant,
        row(),
        row(ref="", text="TRF 200002 from Omer"),
        row(ref=300003),
        row(ref="FT400004", credit="14,000"),
        row(ref="XX123456", credit="700"),
        row(ref="ZZ999999", credit="555", text="nobody's"),
    )
    assert numbers("ready", accountant) == [exact.number, in_text.number, zeros.number]
    review = {i["payment"]["number"]: i for i in listed("review", accountant)}
    assert {n: i["grade"] for n, i in review.items()} == {
        amount.number: "amount_differs",
        weak.number: "weak",
    }
    (candidate,) = review[weak.number]["candidates"]
    assert (candidate["reference_matches"], candidate["amount_matches"]) == (False, True)
    gone = {i["payment"]["number"]: i for i in listed("missing", accountant)}
    assert list(gone) == [missing.number, edge.number]
    assert gone[missing.number]["covered"] == {"period_from": sk.FIRST, "period_to": sk.LAST}
    assert not gone[missing.number]["near_edge"]
    assert gone[edge.number]["near_edge"]
    assert numbers("uncovered", accountant) == [outside.number]
    unclaimed = sq.unclaimed(sk.bok(), page=1, page_size=25)["items"]
    assert [(d["reference"], [h["number"] for h in d["payments"]]) for d in unclaimed] == [
        ("XX123456", [weak.number]),
        ("ZZ999999", []),
    ]
    view = sq.overview(sk.bok())
    assert view["counts"] == {
        "ready": 3,
        "review": 2,
        "missing": 2,
        "uncovered": 1,
        "unclaimed": 2,
    }
    assert view["covered"] == [{"period_from": sk.FIRST, "period_to": sk.LAST}]
    assert card.number not in [*gone, *review]


def test_without_a_statement_nothing_is_missing(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    assert numbers("missing", accountant) == []
    assert numbers("uncovered", accountant) == [p.number]


def test_a_statement_taken_today_does_not_cover_today(accountant: User, cashier: User) -> None:
    today = timezone.localdate()
    p = sk.transfer(cashier, on=today)
    sk.load(
        accountant,
        row(day=today.strftime("%d/%m/%Y"), ref="FT777777", credit="1"),
        period=(today - timedelta(days=9), today),
    )
    assert numbers("missing", accountant) == []
    assert numbers("uncovered", accountant) == [p.number]


def test_a_transfer_confirmed_by_hand_is_checked_too(accountant: User, cashier: User) -> None:
    """It keeps its deposit (no second payment can use it), and shows when no deposit came."""
    seen = sk.transfer(cashier, "FT100001")
    unseen = sk.transfer(cashier, "FT100009", "888")
    for p in (seen, unseen):
        pay.confirm_transfer(p, actor=accountant, note="by hand")
    sup = fin.staff("cashier_supervisor")
    again = sk.transfer(
        cashier, "FT100001", override_reason="DUPLICATE_VERIFIED", override_approver=sup
    )
    sk.load(accountant, row())
    assert sq.unclaimed(sk.bok(), page=1, page_size=25)["items"] == []
    missing = listed("missing", accountant)
    assert [(i["payment"]["number"], i["payment"]["verification"]) for i in missing] == [
        (unseen.number, "confirmed"),
        (again.number, "pending"),
    ]
    refused(
        "BANK_DEPOSIT_NOT_A_MATCH",
        lambda: st.confirm_with_deposit(
            again.pk, BankDeposit.objects.get().pk, actor=accountant, note="x"
        ),
    )


def test_a_late_deposit_still_belongs_to_the_transfer_confirmed_by_hand(
    accountant: User, cashier: User
) -> None:
    early = sk.transfer(cashier, "FT100001", on=date(2026, 5, 20))
    pay.confirm_transfer(early, actor=accountant, note="by hand")
    sk.load(accountant, row())
    assert sq.unclaimed(sk.bok(), page=1, page_size=25)["items"] == []
    assert numbers("missing", accountant) == []


def test_drawer_cash_and_payer_transfers_are_not_unclaimed(accountant: User, cashier: User) -> None:
    shift = pay.open_shift(cashier, D(5000))
    pay.cash_handover(shift, D(3000), "bank_deposit", actor=cashier, bank_reference="DEP-2001")
    handover = CashHandover.objects.get()
    day = timezone.localdate(handover.handed_at)
    sk.load(
        accountant,
        row(day=day.strftime("%d/%m/%Y"), ref="DEP 2001", credit=3000),
        period=(day, day),
    )
    assert sq.unclaimed(sk.bok(), page=1, page_size=25)["items"] == []


def test_a_rejected_transfer_whose_money_came_is_pointed_at(
    accountant: User, cashier: User
) -> None:
    p = sk.transfer(cashier)
    pay.reject_transfer(p, actor=accountant, reason="NOT_RECEIVED")
    sk.load(accountant, row())
    (deposit,) = sq.unclaimed(sk.bok(), page=1, page_size=25)["items"]
    assert deposit["payments"] == [
        {"payment_id": p.pk, "number": p.number, "verification": "rejected", "by": "reference"}
    ]


# --- confirming ------------------------------------------------------------------------------


def test_confirming_goes_through_the_confirmation_service(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    statement = sk.load(accountant, row())
    deposit = BankDeposit.objects.get()
    st.confirm_with_deposit(p.pk, deposit.pk, actor=accountant, note=ACCOUNTANT_NOTE)
    p.refresh_from_db()
    assert (p.verification, p.verified_by) == ("confirmed", accountant)
    assert p.verified_at is not None
    match = BankMatch.objects.get()
    assert (match.payment, match.deposit, match.grade) == (p, deposit, "exact")
    entry = JournalEntry.objects.order_by("-id")[0]
    assert {
        (ln.account_id and ln.account.code, ln.debit, ln.credit) for ln in entry.lines.all()
    } == {
        ("BANK", p.amount, D(0)),
        ("BANK_PENDING", D(0), p.amount),
    }
    events = apps.get_model("payments", "PaymentEvent").objects.filter(
        pgh_obj_id=p.pk, verification="confirmed"
    )
    reasons = [e.pgh_context.metadata["reason"] for e in events]
    assert reasons == [f"confirm: {ACCOUNTANT_NOTE} [statement {statement.pk}, row 2]"]
    fin.assert_books_balance()
    assert sq.overview(sk.bok())["counts"]["unclaimed"] == 0


def test_it_releases_the_service_that_waited_for_the_money(accountant: User, cashier: User) -> None:
    """The confirmed-money policy (ADR 0033): loading releases nothing, confirming does."""
    Policy.load()
    Policy.objects.update(confirmed_money_kinds=["procedure"])
    visit = fin.visit()
    [line] = fin.order(visit, fin.staff("doctor"), fin.priced("procedure", "80.00"))
    invoice = fin.invoice(visit, cashier)
    p = pay.record_payment(
        pay.open_shift(cashier, D(0)),
        invoice.patient,
        "bank_transfer",
        D("80.00"),
        actor=cashier,
        bank=sk.bok(),
        reference="FT100001",
        transfer_date=date(2026, 6, 5),
        allocations=[(invoice, D("80.00"))],
    )
    sk.load(accountant, row(credit="80"))
    assert [waiting.pk for waiting in orders.awaiting_confirmation()] == [line.pk]
    (result,) = st.confirm_selection(
        [(p.pk, BankDeposit.objects.get().pk)], actor=accountant, note="June"
    )
    assert result.code is None
    assert not orders.awaiting_confirmation().exists()


def test_the_existing_refusals_still_hold(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    sk.load(accountant, row())
    deposit = BankDeposit.objects.get()

    def confirm(actor: User, note: str = "seen") -> Any:
        return lambda: st.confirm_with_deposit(p.pk, deposit.pk, actor=actor, note=note)

    with pytest.raises(PermissionRequired):
        confirm(cashier)()
    both = fin.staff("cashier_supervisor")
    own = sk.transfer(both, "FT100002")
    sk.load(accountant, row(ref="FT100002"))
    mine = BankDeposit.objects.get(reference="FT100002")
    refused(
        "SELF_CONFIRMATION_NOT_ALLOWED",
        lambda: st.confirm_with_deposit(own.pk, mine.pk, actor=both, note="seen"),
    )
    refused("REASON_REQUIRED", confirm(accountant, "  "))
    pay.reject_transfer(p, actor=accountant, reason="NOT_RECEIVED")
    refused("PAYMENT_NOT_PENDING", confirm(accountant))
    assert not BankMatch.objects.exists()


def test_a_weak_match_is_one_persons_choice_never_a_selection(
    accountant: User, cashier: User
) -> None:
    p = sk.transfer(cashier, "FT999999")
    sk.load(accountant, row(ref=""), row(ref="", text="another"))
    a, b = BankDeposit.objects.order_by("id")
    (result,) = st.confirm_selection([(p.pk, a.pk)], actor=accountant, note="all")
    assert result.code == "BANK_MATCH_NOT_EXACT"
    p.refresh_from_db()
    assert p.verification == "pending"
    st.confirm_with_deposit(p.pk, b.pk, actor=accountant, note="sender named on the phone")
    assert BankMatch.objects.get().grade == "several"


def test_another_amount_is_never_confirmed(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    sk.load(accountant, row(credit="14,999"))
    refused(
        "BANK_DEPOSIT_AMOUNT_DIFFERS",
        lambda: st.confirm_with_deposit(
            p.pk, BankDeposit.objects.get().pk, actor=accountant, note="x"
        ),
    )


def test_a_selection_confirms_one_by_one_and_names_refusals(
    accountant: User, cashier: User
) -> None:
    a, b, c = (sk.transfer(cashier, f"FT10000{i}") for i in (1, 2, 3))
    sk.load(accountant, *(row(ref=f"FT10000{i}") for i in (1, 2, 3)))
    ids = {d.reference: d.pk for d in BankDeposit.objects.all()}
    pay.confirm_transfer(b, actor=accountant, note="by hand meanwhile")
    results = st.confirm_selection(
        [(a.pk, ids["FT100001"]), (b.pk, ids["FT100002"]), (c.pk, ids["FT100001"]), (c.pk + 99, 0)],
        actor=accountant,
        note="June",
    )
    assert [r.code for r in results] == [
        None,
        "PAYMENT_NOT_PENDING",
        "BANK_DEPOSIT_USED",
        "BANK_DEPOSIT_NOT_A_MATCH",
    ]
    c.refresh_from_db()
    assert c.verification == "pending"
    for pairs in ([], [(c.pk, ids["FT100003"])] * 2, [(i, i) for i in range(101)]):
        refused(
            "BANK_SELECTION_INVALID",
            lambda p=pairs: st.confirm_selection(p, actor=accountant, note="x"),
        )


def test_a_rejected_confirmation_keeps_its_deposit_used(accountant: User, cashier: User) -> None:
    p = sk.transfer(cashier)
    sk.load(accountant, row())
    deposit = BankDeposit.objects.get()
    st.confirm_with_deposit(p.pk, deposit.pk, actor=accountant, note="x")
    pay.reject_transfer(p, actor=accountant, reason="NOT_RECEIVED")
    other = sk.transfer(cashier, "FT111111")
    refused(
        "BANK_DEPOSIT_USED",
        lambda: st.confirm_with_deposit(other.pk, deposit.pk, actor=accountant, note="x"),
    )


# --- the database's own guards ---------------------------------------------------------------


def _guarded(code: str, call: Any) -> None:
    with pytest.raises(DatabaseError, match=code), transaction.atomic():
        call()


def test_the_database_refuses_what_the_service_would(accountant: User, cashier: User) -> None:
    p, q = sk.transfer(cashier), sk.transfer(cashier, "FT100002")
    small = sk.transfer(cashier, "FT100003", "5")
    sk.load(accountant, row(), row(ref="FT100002"))
    one, two = BankDeposit.objects.order_by("id")

    def tie(payment: Payment, deposit: BankDeposit) -> Any:
        return lambda: BankMatch.objects.create(
            payment=payment, deposit=deposit, grade="weak", created_by=accountant
        )

    _guarded("BANK_MATCH_INVALID", tie(p, one))  # not confirmed
    pay.confirm_transfer(small, actor=accountant, note="x")
    _guarded("BANK_MATCH_INVALID", tie(small, one))  # another amount
    st.confirm_with_deposit(p.pk, one.pk, actor=accountant, note="x")
    pay.confirm_transfer(q, actor=accountant, note="x")
    _guarded("payments_bankmatch_deposit_id", tie(q, one))
    _guarded("payments_bankmatch_payment_id", tie(p, two))
    match = BankMatch.objects.all()
    _guarded("APPEND_ONLY", lambda: match.update(grade="exact"))
    _guarded("APPEND_ONLY", match.delete)
    _guarded("BANK_DEPOSIT_READONLY", lambda: BankDeposit.objects.update(amount=1))

    def forget() -> None:
        BankStatementRow.objects.all().delete()
        BankStatement.objects.all().delete()

    _guarded("BANK_STATEMENT_PERMANENT", forget)
    twin = BankDeposit.objects.get(pk=two.pk)
    twin.pk = None
    _guarded("payments_deposit_once", twin.save)


def test_names_never_reach_a_log(accountant: User, monkeypatch: Any, caplog: Any) -> None:
    """A row the database refuses quotes itself in the error; the service drops that text."""
    monkeypatch.setattr(st.bs, "MAX_PERIOD_DAYS", 400)
    real = BankDeposit.__init__

    def broken(self: Any, *args: Any, **kwargs: Any) -> None:
        if kwargs:
            kwargs["amount"] = D(-1)
        real(self, *args, **kwargs)

    monkeypatch.setattr(BankDeposit, "__init__", broken)
    with pytest.raises(DomainError) as err:
        sk.load(accountant, row(text="Transfer from Secret Person"))
    assert err.value.code == "BANK_STATEMENT_NOT_SAVED"
    assert err.value.__cause__ is None
    assert "Secret" not in f"{err.value} {err.value.details} {caplog.text}"


# --- API -------------------------------------------------------------------------------------

BASE = "/api/payments/bank-statements"


def _upload(actor: kit.Actor, path: str, content: bytes, **fields: Any) -> Any:
    token = actor.api.csrftoken or actor.api.fetch_csrf()
    data = {"file": SimpleUploadedFile("june.csv", content), "bank": "BOK", **fields}
    return actor.api.django.post(path, data, headers={"X-CSRFToken": token})


def test_the_api_from_file_to_confirmation(make_user: Any, caplog: Any) -> None:
    accountant = kit.actor(make_user, "acc", "accountant")
    cashier = make_user("cash", roles=["cashier"])
    p = sk.transfer(cashier, sender_name="Osman Ali")
    weak = sk.transfer(cashier, "FT999999", "700")
    content = sk.as_csv([sk.HEADER, row(text="From Osman"), row(ref="", credit=700)])

    seen = kit.ok(_upload(accountant, f"{BASE}/inspect", content))
    assert [c["name"] for c in seen["columns"]] == sk.HEADER
    assert kit.ok(_upload(accountant, f"{BASE}/inspect", content, header_row=2))["header_row"] == 2
    layout = {**seen["layout"]["columns"], "date_order": "dmy"}
    kit.error(
        _upload(accountant, f"{BASE}/preview", content, **{**layout, "date_order": ""}),
        409,
        "BANK_STATEMENT_LAYOUT_INVALID",
    )
    preview = kit.ok(_upload(accountant, f"{BASE}/preview", content, **layout))
    assert (preview["new_rows"], preview["incoming_total"]) == (2, "15700.00")
    period = {"period_from": "2026-06-01", "period_to": "2026-06-10"}
    kit.error(
        _upload(
            accountant, BASE, content, **layout, period_from="2026-06-06", period_to="2026-06-10"
        ),
        409,
        "BANK_STATEMENT_PERIOD_INVALID",
    )
    loaded = kit.ok(_upload(accountant, BASE, content, **layout, **period), 201)
    assert (loaded["new_rows"], loaded["confirmed_payments"]) == (2, 0)

    ready = kit.ok(accountant.api.get(f"{BASE}/matches?bank=BOK&which=ready"))
    (item,) = ready["items"]
    assert item["payment"]["id"] == p.pk
    pair = {"payment_id": p.pk, "deposit_id": item["candidates"][0]["id"]}
    done = kit.ok(
        accountant.api.post(f"{BASE}/confirm", {"items": [pair], "note": "June statement"})
    )
    assert done == {"confirmed": 1, "results": [{"payment_id": p.pk, "code": None}]}

    (item,) = kit.ok(accountant.api.get(f"{BASE}/matches?bank=BOK&which=review"))["items"]
    deposit = item["candidates"][0]["id"]
    body = {"payment_id": weak.pk, "note": "Called the patient"}
    confirmed = kit.ok(accountant.api.post(f"/api/payments/bank-deposits/{deposit}/confirm", body))
    assert confirmed["verification"] == "confirmed"
    listed = kit.ok(accountant.api.get(f"{BASE}?bank=BOK"))
    assert listed["items"][0]["confirmed_payments"] == 2
    kit.error(
        accountant.api.post(f"{BASE}/{loaded['id']}/remove", {"reason": "x"}),
        409,
        "BANK_STATEMENT_IN_USE",
    )
    assert kit.ok(accountant.api.get(f"{BASE}/overview?bank=BOK"))["counts"]["ready"] == 0
    assert kit.ok(accountant.api.get(f"{BASE}/unclaimed?bank=BOK"))["count"] == 0
    kit.error(accountant.api.get(f"{BASE}/overview?bank=NOPE"), 409, "BANK_REQUIRED")
    assert "Osman" not in caplog.text


def test_only_those_who_check_transfers_see_statement_rows(make_user: Any) -> None:
    for role in ("cashier", "receptionist", "doctor", "manager", "pharmacist"):
        who = kit.actor(make_user, f"probe-{role}", role)
        for path in ("/overview?bank=BOK", "/unclaimed?bank=BOK", "/matches?bank=BOK&which=ready"):
            kit.error(who.api.get(f"{BASE}{path}"), 403, "PERMISSION_DENIED")
        kit.error(_upload(who, f"{BASE}/inspect", b"x"), 403, "PERMISSION_DENIED")


# --- races -----------------------------------------------------------------------------------


def _together(*calls: Any) -> list[str]:
    """Run the calls at the same moment on connections of their own; their outcomes, sorted."""
    barrier = threading.Barrier(len(calls))
    out: list[str] = []

    def run(call: Any) -> None:
        try:
            barrier.wait(30)
            call()
            out.append("ok")
        except DomainError as exc:
            out.append(exc.code)
        except Exception as exc:
            out.append(f"{type(exc).__name__}: {exc}")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(c,)) for c in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return sorted(out)


@pytest.mark.django_db(transaction=True)
def test_one_deposit_confirms_one_payment_when_two_people_choose_it() -> None:
    cashier, accountant = fin.staff("cashier"), fin.staff("accountant")
    other = fin.staff("accountant")
    a, b = sk.transfer(cashier, "FT999991"), sk.transfer(cashier, "FT999992")
    sk.load(accountant, row(ref=""))
    deposit = BankDeposit.objects.get().pk
    outcome = _together(
        lambda: st.confirm_with_deposit(a.pk, deposit, actor=accountant, note="x"),
        lambda: st.confirm_with_deposit(b.pk, deposit, actor=other, note="x"),
    )
    assert outcome == ["BANK_DEPOSIT_USED", "ok"]
    assert Payment.objects.filter(verification="confirmed").count() == 1
    assert BankMatch.objects.count() == 1
    fin.assert_books_balance()


@pytest.mark.django_db(transaction=True)
def test_one_payment_is_confirmed_once_with_two_deposits() -> None:
    cashier, accountant = fin.staff("cashier"), fin.staff("accountant")
    p = sk.transfer(cashier, "FT999991")
    sk.load(accountant, row(ref=""), row(ref="", text="b"))
    one, two = BankDeposit.objects.values_list("pk", flat=True)
    outcome = _together(
        lambda: st.confirm_with_deposit(p.pk, one, actor=accountant, note="x"),
        lambda: st.confirm_with_deposit(p.pk, two, actor=accountant, note="x"),
    )
    assert outcome == ["PAYMENT_NOT_PENDING", "ok"]
    assert BankMatch.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_the_same_file_loaded_twice_at_once_adds_once() -> None:
    accountant = fin.staff("accountant")
    rows = [row(), row(), row(ref="FT100002")]
    outcome = _together(*[lambda: sk.load(accountant, *rows)] * 3)
    assert outcome == ["ok", "ok", "ok"]
    assert BankDeposit.objects.count() == 3
    assert BankStatementRow.objects.count() == 9


@pytest.mark.django_db(transaction=True)
def test_removing_and_confirming_at_once_never_loses_the_evidence() -> None:
    cashier, accountant = fin.staff("cashier"), fin.staff("accountant")
    p = sk.transfer(cashier)
    statement = sk.load(accountant, row())
    deposit = BankDeposit.objects.get().pk
    _together(
        lambda: st.confirm_with_deposit(p.pk, deposit, actor=accountant, note="x"),
        lambda: st.remove_statement(statement.pk, actor=accountant, reason="x"),
    )
    p.refresh_from_db()
    statement.refresh_from_db()
    # Either the payment has its deposit, or the statement went and the payment still waits.
    assert (p.verification == "confirmed") == BankMatch.objects.exists()
    assert (statement.removed_at is None) == BankMatch.objects.exists()
