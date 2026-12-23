"""Confirmed money before performing (G3, ADR 0033): with a service kind selected in the
policy, no work starts and no stock leaves for it while its transfer is unconfirmed.

Every path goes through the real services (invoice, payment, dispense, lab, queue); the
database guards are driven with direct writes. With no kind selected nothing changes.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.exceptions import ValidationError
from django.db import connections, transaction
from django.db.models import Q
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import Invoice
from apps.core import services as core
from apps.core.models import Policy, User
from apps.core.tests import builders as b
from apps.lab import services as lab
from apps.lab.models import LabParameter, LabTest
from apps.ops import integrity
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.patients.models import Patient
from apps.payments import services as pay
from apps.payments.models import Bank, Payment
from apps.payments.tests import fin
from apps.pharmacy import services as ps
from apps.pharmacy.models import Dispense, DispenseLine
from apps.visits import services as visits
from apps.visits.models import QueueEntry
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db

WAITS = "LINE_AWAITING_CONFIRMATION"
ALL_KINDS = ["consultation", "lab", "procedure", "drug", "consumable"]


@pytest.fixture(autouse=True)
def _seed(_reference_data: None) -> None:
    fin.seed()


@pytest.fixture
def staff() -> SimpleNamespace:
    return SimpleNamespace(
        cashier=fin.staff("cashier"),
        supervisor=fin.staff("cashier_supervisor"),
        manager=fin.staff("manager"),
        doctor=fin.staff("doctor"),
        nurse=fin.staff("nurse"),
        pharmacist=fin.staff("pharmacist"),
        tech=fin.staff("lab_tech"),
    )


def policy_for(*kinds: str) -> None:
    Policy.load()
    Policy.objects.update(confirmed_money_kinds=sorted(kinds))


def code_of(call: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as exc:
        call()
    return exc.value.code


def fresh(line: ServiceLine) -> ServiceLine:
    return ServiceLine.objects.get(pk=line.pk)


def shift_of(cashier: User) -> Any:
    return pay.current_shift(cashier) or pay.open_shift(cashier, D("0.00"))


def transfer(
    cashier: User, inv: Invoice, amount: str | None = None, method: str = "bank_transfer"
) -> Payment:
    """Money the payer's phone shows as sent: recorded pending, on this invoice."""
    due = billing.invoice_position(inv).outstanding if amount is None else D(amount)
    return pay.record_payment(
        shift_of(cashier),
        inv.patient,
        method,
        due,
        actor=cashier,
        bank=Bank.objects.get(code="BOK"),
        reference=f"FT{b.n()}",
        allocations=[(inv, due)],
    )


def cash(cashier: User, inv: Invoice, amount: str | None = None) -> Payment:
    due = billing.invoice_position(inv).outstanding if amount is None else D(amount)
    return pay.record_payment(
        shift_of(cashier), inv.patient, "cash", due, actor=cashier, allocations=[(inv, due)]
    )


def confirm(payment: Payment, staff: SimpleNamespace) -> None:
    pay.confirm_transfer(payment, actor=staff.supervisor, note="on the bank statement")


def paid_by_transfer(
    staff: SimpleNamespace, service: Any, *, quantity: int = 1, method: str = "bank_transfer"
) -> tuple[ServiceLine, Payment]:
    v = fin.visit()
    [line] = fin.order(v, staff.doctor, service, quantity=quantity)
    payment = transfer(staff.cashier, fin.invoice(v, staff.cashier), method=method)
    return fresh(line), payment


def stocked(qty: int = 100, kind: str = "drug") -> tuple[Any, Any]:
    """A priced item with stock in a dispensing store."""
    st = b.store()
    st.allows_dispense = True
    st.save()
    it = b.item()
    if kind != "drug":
        type(it.service).objects.filter(pk=it.service_id).update(kind=kind)
        it.service.refresh_from_db()
    fin.set_price(it.service, "10.00")
    batch = b.batch(it, expiry=timezone.localdate() + timedelta(days=200))
    b.stock_move(batch, st, str(qty))
    return it, st


def dispense(line: ServiceLine, store: Any, actor: User, qty: int, **kw: Any) -> Dispense:
    return ps.dispense(
        visit=line.visit,
        store=store,
        actor=actor,
        requests=[ps.DispenseRequest(service_line_id=line.pk, quantity=qty, **kw)],
    )


def lab_test() -> LabTest:
    test = LabTest.objects.create(
        service=fin.priced("lab", "100.00"), code=f"T{b.n()}", sample_type="whole_blood"
    )
    LabParameter.objects.create(test=test, code="HB", name_ar="خ", name_en="Hb", unit="g/dL")
    return test


def assert_marks_match_documents() -> None:
    [result] = integrity.run(["unconfirmed_money"]).results
    assert result.ok, result.problems


# --- off by default ---------------------------------------------------------------------------


def test_off_by_default_a_pending_transfer_is_enough(staff) -> None:
    assert Policy.load().confirmed_money_kinds == []
    it, st = stocked()
    line, _ = paid_by_transfer(staff, it.service, quantity=2)
    assert (line.billing_status, line.unconfirmed_money) == ("settled", True)  # known, not used
    assert not orders.line_status(line).awaiting_confirmation
    assert orders.doctor_status(line) == "paid"
    assert list(orders.awaiting_confirmation()) == []
    assert line in ps.dispense_worklist()
    dispense(line, st, staff.pharmacist, 2)
    assert fresh(line).fulfilment_status == "performed"

    procedure, _ = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    orders.perform_procedure(procedure, staff.nurse)
    test, _ = paid_by_transfer(staff, lab_test().service)
    lab.collect_sample(visit=test.visit, lines=[test], actor=staff.tech)
    assert_marks_match_documents()


def test_only_the_selected_kinds_wait(staff) -> None:
    policy_for("drug")
    procedure, _ = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    orders.perform_procedure(procedure, staff.nurse)
    assert fresh(procedure).fulfilment_status == "performed"


# --- a forged notice opens no door ------------------------------------------------------------


@pytest.mark.parametrize("kind", ["drug", "consumable"])
@pytest.mark.parametrize("method", ["bank_transfer", "qr", "card"])
def test_no_stock_leaves_until_the_transfer_is_confirmed(staff, kind, method) -> None:
    policy_for(kind)
    it, st = stocked(kind=kind)
    line, payment = paid_by_transfer(staff, it.service, quantity=3, method=method)
    assert line not in ps.dispense_worklist()
    assert [ln.pk for ln in orders.awaiting_confirmation()] == [line.pk]
    assert orders.doctor_status(line) == "awaiting_confirmation"
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 3)) == WAITS
    assert ps.on_hand(it, st) == 100

    confirm(payment, staff)
    assert line in ps.dispense_worklist()
    assert not orders.awaiting_confirmation().exists()
    dispense(line, st, staff.pharmacist, 3)
    assert ps.on_hand(it, st) == 97
    assert_marks_match_documents()


def test_walk_in_pharmacy_sale_waits_too(staff) -> None:
    from apps.pharmacy import desk

    policy_for("drug")
    it, st = stocked()
    sale = desk.create_sale(
        actor=staff.pharmacist,
        patient_id=fin.patient().pk,
        customer=None,
        items=[{"service_id": it.service_id, "quantity": 2, "note": ""}],
    )
    inv = Invoice.objects.get(visit_id=sale["visit_id"])
    inv = billing.approve_invoice(inv, actor=staff.cashier)
    payment = transfer(staff.cashier, inv)
    line = ServiceLine.objects.get(visit=inv.visit)
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 2)) == WAITS
    confirm(payment, staff)
    dispense(line, st, staff.pharmacist, 2)


def test_no_lab_or_procedure_work_until_confirmed(staff) -> None:
    policy_for("lab", "procedure")
    test, pay_test = paid_by_transfer(staff, lab_test().service)
    procedure, pay_procedure = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    assert test not in lab.worklist()
    assert procedure not in orders.procedure_worklist()
    for call in (
        lambda: lab.collect_sample(visit=test.visit, lines=[test], actor=staff.tech),
        lambda: orders.start_line(test, staff.tech),
        lambda: orders.perform_line(test, staff.tech),
        lambda: orders.perform_procedure(procedure, staff.nurse),
        lambda: orders.start_line(procedure, staff.nurse),
    ):
        assert code_of(call) == WAITS
    confirm(pay_test, staff)
    confirm(pay_procedure, staff)
    lab.collect_sample(visit=test.visit, lines=[test], actor=staff.tech)
    orders.perform_procedure(procedure, staff.nurse)


def fee_doctor() -> Any:
    profile = b.doctor()
    profile.consultation_service = fin.priced("consultation", "50.00")
    profile.save()
    return profile


def consultation(staff: SimpleNamespace) -> tuple[QueueEntry, ServiceLine, Payment]:
    profile = fee_doctor()
    v = visits.create_visit(patient=b.patient(), actor=staff.cashier, doctor=profile)
    line = ServiceLine.objects.get(visit=v, order_source="consultation_fee")
    payment = transfer(staff.cashier, fin.invoice(v, staff.cashier))
    return QueueEntry.objects.get(visit=v), fresh(line), payment


def test_the_doctor_does_not_call_until_the_fee_is_confirmed(staff) -> None:
    policy_for("consultation")
    entry, line, payment = consultation(staff)
    assert not visits.is_ready(entry)
    assert list(visits.queue(department=entry.department)) == []
    [row] = visits.board(department=entry.department)
    assert (row.blocked, row.awaiting) == (True, True)  # type: ignore[attr-defined]
    assert code_of(lambda: visits.call_patient(entry, actor=staff.doctor)) == WAITS
    assert code_of(lambda: visits.start_consultation(entry, actor=staff.doctor)) == WAITS
    confirm(payment, staff)
    assert visits.is_ready(entry)
    [row] = visits.board(department=entry.department)
    assert (row.blocked, row.awaiting) == (False, False)  # type: ignore[attr-defined]
    entry = visits.start_consultation(entry, actor=staff.doctor)
    visits.finish_consultation(entry, actor=staff.doctor)
    assert fresh(line).fulfilment_status == "performed"


def test_an_unpaid_fee_still_says_unpaid(staff) -> None:
    policy_for("consultation")
    profile = fee_doctor()
    v = visits.create_visit(patient=b.patient(), actor=staff.cashier, doctor=profile)
    entry = QueueEntry.objects.get(visit=v)
    assert code_of(lambda: visits.call_patient(entry, actor=staff.doctor)) == "QUEUE_NOT_READY"


# --- what counts as confirmed -----------------------------------------------------------------


def test_cash_never_waits(staff) -> None:
    policy_for(*ALL_KINDS)
    it, st = stocked()
    v = fin.visit()
    [line] = fin.order(v, staff.doctor, it.service, quantity=2)
    cash(staff.cashier, fin.invoice(v, staff.cashier))
    assert not fresh(line).unconfirmed_money
    dispense(line, st, staff.pharmacist, 2)


def test_cash_and_a_transfer_on_one_line_waits_for_the_transfer(staff) -> None:
    policy_for("drug")
    Policy.objects.update(allow_partial_payment=True)
    it, st = stocked()
    v = fin.visit()
    [line] = fin.order(v, staff.doctor, it.service, quantity=10)
    inv = fin.invoice(v, staff.cashier)
    cash(staff.cashier, inv, "60.00")
    assert fresh(line).billing_status == "invoiced"
    payment = transfer(staff.cashier, inv)
    assert (fresh(line).billing_status, fresh(line).unconfirmed_money) == ("settled", True)
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 1)) == WAITS
    confirm(payment, staff)
    dispense(line, st, staff.pharmacist, 10)


def test_confirmed_money_releases_the_first_lines_of_an_invoice(staff) -> None:
    """60 in cash covers the first line (50): it goes on. The second needs the transfer."""
    policy_for("procedure")
    Policy.objects.update(allow_partial_payment=True)
    v = fin.visit()
    first, second = fin.order(
        v, staff.doctor, fin.priced("procedure", "50.00"), fin.priced("procedure", "50.00")
    )
    inv = fin.invoice(v, staff.cashier)
    transfer(staff.cashier, inv, "40.00")
    cash(staff.cashier, inv, "60.00")
    assert [fresh(x).unconfirmed_money for x in (first, second)] == [False, True]
    orders.perform_procedure(first, staff.nurse)
    assert code_of(lambda: orders.perform_procedure(second, staff.nurse)) == WAITS
    assert_marks_match_documents()


def test_a_line_the_payer_covers_never_waits(staff) -> None:
    policy_for("procedure")
    insurer = fin.payer(percent="100")
    v = fin.visit(payer_obj=insurer)
    [covered] = fin.order(v, staff.doctor, fin.priced("procedure", "80.00"))
    fin.invoice(v, staff.cashier)
    assert (fresh(covered).billing_status, fresh(covered).unconfirmed_money) == ("settled", False)
    orders.perform_procedure(covered, staff.nurse)

    # A patient share paid by transfer waits, whatever the payer's part is.
    shared = fin.payer(percent="80")
    v = fin.visit(payer_obj=shared)
    [line] = fin.order(v, staff.doctor, fin.priced("procedure", "80.00"))
    transfer(staff.cashier, fin.invoice(v, staff.cashier))
    assert code_of(lambda: orders.perform_procedure(line, staff.nurse)) == WAITS


def test_credit_from_an_unconfirmed_transfer_is_not_spent_as_confirmed(staff) -> None:
    """The remainder of a pending transfer put on another invoice is still that transfer."""
    policy_for("procedure")
    pat: Patient = fin.patient()
    v = fin.visit(pat)
    [line] = fin.order(v, staff.doctor, fin.priced("procedure", "30.00"))
    inv = fin.invoice(v, staff.cashier)
    payment = pay.record_payment(
        shift_of(staff.cashier),
        pat,
        "bank_transfer",
        D("30.00"),
        actor=staff.cashier,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-CREDIT",
    )
    with pytest.raises(DomainError):  # not credit to spend (ADR 0015)
        pay.record_payment(
            shift_of(staff.cashier),
            pat,
            "patient_credit",
            D("30.00"),
            actor=staff.cashier,
            allocations=[(inv, D("30.00"))],
        )
    pay.allocate(payment, [(inv, D("30.00"))], actor=staff.cashier)
    assert code_of(lambda: orders.perform_procedure(line, staff.nurse)) == WAITS
    confirm(payment, staff)
    orders.perform_procedure(line, staff.nurse)


def test_credit_from_confirmed_money_never_waits(staff) -> None:
    policy_for("procedure")
    pat = fin.patient()
    v = fin.visit(pat)
    [line] = fin.order(v, staff.doctor, fin.priced("procedure", "30.00"))
    inv = fin.invoice(v, staff.cashier)
    shift = shift_of(staff.cashier)
    pay.record_payment(shift, pat, "cash", D("30.00"), actor=staff.cashier)
    pay.record_payment(
        shift,
        pat,
        "patient_credit",
        D("30.00"),
        actor=staff.cashier,
        allocations=[(inv, D("30.00"))],
    )
    assert fresh(line).billing_status == "settled"
    orders.perform_procedure(line, staff.nurse)


# --- the only override -------------------------------------------------------------------------


def test_perform_first_authorization_is_the_override(staff) -> None:
    policy_for("drug")
    it, st = stocked()
    line, _ = paid_by_transfer(staff, it.service, quantity=2)
    auth = orders.authorize_perform_first(
        [line], actor=staff.manager, reason="EMERGENCY", kind="emergency"
    )
    assert line in ps.dispense_worklist()
    assert not orders.awaiting_confirmation().exists()
    assert orders.needs_authorization(fresh(line))
    dispense(line, st, staff.pharmacist, 1)
    # Withdrawn: what was given stays given, the rest waits like any other line.
    orders.revoke_authorization(auth, actor=staff.manager, note="not urgent any more")
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 1)) == WAITS
    assert orders.awaiting_confirmation().get() == line

    other, _ = paid_by_transfer(staff, it.service, quantity=2)
    orders.authorize_perform_first(
        [other], actor=staff.manager, reason="EMERGENCY", kind="emergency"
    )
    dispense(other, st, staff.pharmacist, 2)
    assert [a.line.pk for a in orders.report_performed_by_authorization()] == [other.pk]


def test_paid_lines_that_do_not_wait_cannot_be_authorized(staff) -> None:
    line, _ = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    code_of(lambda: orders.authorize_perform_first([line], actor=staff.manager, reason="EMERGENCY"))
    assert fresh(line).authorization_id is None


# --- the policy never traps work already under way ---------------------------------------------


def test_policy_switched_on_does_not_trap_a_sample_already_taken(staff) -> None:
    test = lab_test()
    line, _ = paid_by_transfer(staff, test.service)
    sample = lab.collect_sample(visit=line.visit, lines=[line], actor=staff.tech)
    lab.receive_sample(sample, actor=staff.tech)
    assert fresh(line).fulfilment_status == "in_progress"
    policy_for(*ALL_KINDS)
    assert line in lab.worklist()
    assert not orders.awaiting_confirmation().exists()
    assert orders.doctor_status(fresh(line)) == "in_progress"
    orders.perform_line(line, staff.tech)
    assert fresh(line).fulfilment_status == "performed"


def test_policy_switched_on_holds_the_rest_of_a_part_dispensed_line(staff) -> None:
    it, st = stocked()
    line, payment = paid_by_transfer(staff, it.service, quantity=10)
    dispense(line, st, staff.pharmacist, 4)
    policy_for("drug")
    assert line not in ps.dispense_worklist()
    assert [ln.pk for ln in orders.awaiting_confirmation(["drug"])] == [line.pk]
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 6)) == WAITS
    confirm(payment, staff)
    dispense(line, st, staff.pharmacist, 6)
    assert ps.on_hand(it, st) == 90


def test_policy_switched_on_does_not_trap_a_consultation_that_began(staff) -> None:
    entry, line, _ = consultation(staff)
    entry = visits.start_consultation(entry, actor=staff.doctor)
    policy_for("consultation")
    assert not orders.awaiting_confirmation().exists()
    [row] = visits.board(department=entry.department)
    assert not row.awaiting  # type: ignore[attr-defined]
    visits.finish_consultation(entry, actor=staff.doctor)
    assert fresh(line).fulfilment_status == "performed"


def test_a_called_patient_waits_when_the_policy_is_switched_on(staff) -> None:
    """Called is not begun: the door is still closed to unconfirmed money."""
    entry, _, payment = consultation(staff)
    entry = visits.call_patient(entry, actor=staff.doctor)
    policy_for("consultation")
    assert code_of(lambda: visits.start_consultation(entry, actor=staff.doctor)) == WAITS
    confirm(payment, staff)
    visits.start_consultation(entry, actor=staff.doctor)


def test_performed_work_is_left_alone_and_rejection_makes_it_a_debt(staff) -> None:
    line, payment = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    orders.perform_procedure(line, staff.nurse)
    policy_for("procedure")
    assert not orders.awaiting_confirmation().exists()
    assert orders.doctor_status(fresh(line)) == "done"
    pay.reject_transfer(payment, actor=staff.supervisor, reason="NOT_RECEIVED")
    line = fresh(line)
    assert (line.billing_status, line.fulfilment_status) == ("invoiced", "performed")
    assert not line.unconfirmed_money
    assert_marks_match_documents()


def test_a_rejected_transfer_closes_the_line_as_before(staff) -> None:
    policy_for("drug")
    it, st = stocked()
    line, payment = paid_by_transfer(staff, it.service, quantity=2)
    pay.reject_transfer(payment, actor=staff.supervisor, reason="NOT_RECEIVED")
    assert (fresh(line).billing_status, fresh(line).unconfirmed_money) == ("invoiced", False)
    assert not orders.awaiting_confirmation().exists()
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 2)) == "LINE_NOT_ELIGIBLE"


def test_a_transfer_rejected_after_confirmation_closes_what_was_not_given(staff) -> None:
    policy_for("drug")
    it, st = stocked()
    line, payment = paid_by_transfer(staff, it.service, quantity=10)
    confirm(payment, staff)
    dispense(line, st, staff.pharmacist, 4)
    pay.reject_transfer(payment, actor=staff.supervisor, reason="NOT_RECEIVED")
    assert code_of(lambda: dispense(line, st, staff.pharmacist, 6)) == "LINE_NOT_ELIGIBLE"
    assert ps.on_hand(it, st) == 96


def test_confirming_one_transfer_releases_every_invoice_it_is_on(staff) -> None:
    policy_for("procedure")
    pat = fin.patient()
    lines, invoices = [], []
    for _ in range(2):
        v = fin.visit(pat)
        lines += fin.order(v, staff.doctor, fin.priced("procedure", "30.00"))
        invoices.append(fin.invoice(v, staff.cashier))
    payment = pay.record_payment(
        shift_of(staff.cashier),
        pat,
        "bank_transfer",
        D("60.00"),
        actor=staff.cashier,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-TWO",
        allocations=[(inv, D("30.00")) for inv in invoices],
    )
    settled_at = [fresh(x).settled_at for x in lines]
    assert orders.awaiting_confirmation().count() == 2
    confirm(payment, staff)
    assert not orders.awaiting_confirmation().exists()
    assert [fresh(x).settled_at for x in lines] == settled_at  # paid when it was paid
    fin.assert_books_balance()


def test_crediting_a_waiting_line_clears_its_mark(staff) -> None:
    policy_for("procedure")
    line, _ = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    inv = Invoice.objects.get(visit=line.visit)
    note = billing.create_credit_note(
        inv, [(inv.lines.get(), 1)], actor=staff.cashier, reason="PRICE_ERROR"
    )
    billing.approve_credit_note(note, actor=staff.supervisor)
    assert (fresh(line).billing_status, fresh(line).unconfirmed_money) == ("credited", False)
    assert_marks_match_documents()


# --- the lists say the same as the rule --------------------------------------------------------


def test_the_money_filter_agrees_with_the_rule(staff) -> None:
    it, _ = stocked()
    services = [it.service, fin.priced("procedure", "40.00"), lab_test().service]
    lines = [paid_by_transfer(staff, svc)[0] for svc in services]
    v = fin.visit()
    [paid] = fin.order(v, staff.doctor, services[1])
    cash(staff.cashier, fin.invoice(v, staff.cashier))
    [unpaid] = fin.order(fin.visit(), staff.doctor, services[1])
    started, _ = paid_by_transfer(staff, services[1])
    orders.start_line(started, staff.nurse)
    everything = [*lines, paid, unpaid, started]
    for kinds in ([], ["drug"], ["lab", "procedure"], ALL_KINDS):
        policy_for(*kinds)
        for stock in (False, True):
            found = set(
                ServiceLine.objects.filter(orders.money_accepted(stock=stock)).values_list(
                    "pk", flat=True
                )
            )
            require = orders.require_dispensable if stock else orders.require_workable
            allowed = set()
            for line in everything:
                try:
                    require(fresh(line))
                    allowed.add(line.pk)
                except DomainError:
                    pass
            assert found == allowed, (kinds, stock)
    assert ServiceLine.objects.filter(Q(unconfirmed_money=True)).count() == 4


# --- the policy itself --------------------------------------------------------------------------


def test_policy_field_is_validated_and_kept_when_omitted(staff) -> None:
    saved = core.update_policy(staff.manager, confirmed_money_kinds=["lab", "drug", "lab"])
    assert saved.confirmed_money_kinds == ["drug", "lab"]
    # An older screen that does not know the switch keeps it.
    assert core.update_policy(staff.manager, confirmed_money_kinds=None).confirmed_money_kinds == [
        "drug",
        "lab",
    ]
    for bad in (["bed"], ["gold"], "drug"):
        with pytest.raises(ValidationError):
            core.update_policy(staff.manager, confirmed_money_kinds=bad)
    b.db_rejects(
        lambda: Policy.objects.update(confirmed_money_kinds=["bed"]),
        "core_policy_confirmed_money_kinds_valid",
    )
    assert core.update_policy(staff.manager, confirmed_money_kinds=[]).confirmed_money_kinds == []


def test_the_kinds_of_the_screen_are_the_kinds_of_the_policy() -> None:
    from typing import get_args

    from apps.core.models import CONFIRMED_MONEY_KINDS
    from apps.core.schemas import ConfirmedMoneyKind

    assert get_args(ConfirmedMoneyKind) == CONFIRMED_MONEY_KINDS


# --- the database refuses even without the services -------------------------------------------


def test_database_refuses_work_on_unconfirmed_money(staff) -> None:
    line, payment = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    now = timezone.now()
    changes = (
        {"fulfilment_status": "in_progress", "started_at": now, "started_by": staff.nurse},
        {"fulfilment_status": "performed", "performed_at": now, "performed_by": staff.nurse},
    )
    policy_for("procedure")
    for change in changes:
        b.db_rejects(partial(ServiceLine.objects.filter(pk=line.pk).update, **change), WAITS)
    policy_for("lab")  # another kind: not held back
    with transaction.atomic():
        ServiceLine.objects.filter(pk=line.pk).update(**changes[0])
        transaction.set_rollback(True)
    policy_for("procedure")
    confirm(payment, staff)
    ServiceLine.objects.filter(pk=line.pk).update(**changes[1])


def test_database_refuses_a_consultation_that_did_not_begin(staff) -> None:
    entry, line, _ = consultation(staff)
    policy_for("consultation")
    now = timezone.now()

    def finish() -> None:
        ServiceLine.objects.filter(pk=line.pk).update(
            fulfilment_status="performed", performed_at=now, performed_by=staff.doctor
        )

    b.db_rejects(finish, WAITS)
    QueueEntry.objects.filter(pk=entry.pk).update(status="in_progress", started_at=now)
    finish()


def test_database_refuses_stock_for_unconfirmed_money(staff) -> None:
    it, st = stocked()
    line, _ = paid_by_transfer(staff, it.service, quantity=4)
    batch = it.batches.get()

    def give(qty: int) -> None:
        record = Dispense.objects.create(
            number=f"DSP-X{b.n()}", visit=line.visit, store=st, dispensed_by=staff.pharmacist
        )
        move = b.stock_move(batch, st, str(-qty), kind="dispense")
        DispenseLine.objects.create(
            dispense=record,
            service_line=line,
            item=it,
            batch=batch,
            quantity_units=D(qty),
            qty_base=D(qty),
            stock_move=move,
        )

    policy_for("drug")
    b.db_rejects(lambda: give(1), WAITS)
    policy_for()
    give(1)
    orders.start_line(line, staff.pharmacist)
    policy_for("drug")  # the rest of a started line is stock as well
    b.db_rejects(lambda: give(1), WAITS)


def test_the_mark_belongs_to_settled_lines_only(staff) -> None:
    line, _ = paid_by_transfer(staff, fin.priced("procedure", "40.00"))
    # A release from before the column un-settles the line without knowing the mark.
    ServiceLine.objects.filter(pk=line.pk).update(billing_status="invoiced", settled_at=None)
    assert not fresh(line).unconfirmed_money


# --- races ------------------------------------------------------------------------------------


def _race(*calls: Callable[[], Any]) -> list[str]:
    barrier = threading.Barrier(len(calls))
    results = [""] * len(calls)

    def run(i: int, call: Callable[[], Any]) -> None:
        try:
            barrier.wait(timeout=10)
            call()
            results[i] = "ok"
        except DomainError as exc:
            results[i] = exc.code
        except Exception as exc:
            results[i] = f"{type(exc).__name__}: {exc}"
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


@pytest.mark.django_db(transaction=True)
def test_confirming_races_dispensing_safely(staff) -> None:
    """Whoever wins, the outcome is one of two clean ones: given after the confirmation, or
    refused before it (and given at the next try). Never a deadlock, never both."""
    policy_for("drug")
    it, st = stocked()
    left = 100
    for _ in range(4):
        line, payment = paid_by_transfer(staff, it.service, quantity=2)
        given, confirmed = _race(
            partial(dispense, line, st, staff.pharmacist, 2),
            partial(confirm, payment, staff),
        )
        assert confirmed == "ok"
        assert given in ("ok", WAITS), given
        if given == WAITS:
            assert ps.on_hand(it, st) == left
            dispense(line, st, staff.pharmacist, 2)
        left -= 2
        assert ps.on_hand(it, st) == left
        assert fresh(line).fulfilment_status == "performed"
    assert_marks_match_documents()


@pytest.mark.django_db(transaction=True)
def test_rejecting_races_dispensing_safely(staff) -> None:
    """The forged notice is refused while the pharmacist taps: nothing leaves either way."""
    policy_for("drug")
    it, st = stocked()
    line, payment = paid_by_transfer(staff, it.service, quantity=2)
    given, rejected = _race(
        lambda: dispense(line, st, staff.pharmacist, 2),
        lambda: pay.reject_transfer(payment, actor=staff.supervisor, reason="NOT_RECEIVED"),
    )
    assert rejected == "ok"
    assert given in (WAITS, "LINE_NOT_ELIGIBLE"), given
    assert ps.on_hand(it, st) == 100
    assert fresh(line).fulfilment_status == "pending"
