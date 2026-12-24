"""A small center for the doctor share tests, driven through the real services.

Time: a statement is approved after its month, so the tests live in 2025 (:func:`at`), with
the database's own clock running normally behind them.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from unittest import mock

from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import CreditNote, Invoice, InvoiceLine
from apps.core.models import DoctorProfile, Policy, User
from apps.core.tests import builders as b
from apps.doctor_shares import services as shares
from apps.doctor_shares.models import DoctorStatement, ShareRule, StatementLine
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.payments import services as pay
from apps.payments.models import Bank, Payment
from apps.payments.tests import fin

D = Decimal
JAN, FEB, MAR, APR = (date(2025, m, 1) for m in (1, 2, 3, 4))


@contextmanager
def at(day: date, hour: int = 10) -> Generator[None]:
    """The center's clock stands on ``day``."""
    moment = datetime.combine(day, time(hour), tzinfo=timezone.get_default_timezone())
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield


class Center:
    def __init__(self) -> None:
        fin.seed()
        Policy.objects.update(discount_limit_percent={"admin": 100}, allow_partial_payment=True)
        self.admin = fin.staff("admin")
        self.manager = fin.staff("manager")
        self.accountant = fin.staff("accountant")
        self.nurse = fin.staff("nurse")
        self.doctor = self.new_doctor()
        self.other = self.new_doctor()
        with at(JAN, 1):
            self.shift = pay.open_shift(self.admin, D(0))

    def new_doctor(self) -> DoctorProfile:
        return DoctorProfile.objects.create(user=fin.staff("doctor"), department=b.department())

    # --- rules ---

    def rule(self, percent: str | None = None, **kw: Any) -> ShareRule:
        day = kw.pop("on", JAN)
        fields = {
            "actor": self.manager,
            "method": "percent" if percent is not None else "fixed",
            "percent": None if percent is None else D(percent),
            "basis": "billed",
            "starts_on": day,
            **kw,
        }
        if "service" not in fields:
            fields.setdefault("service_kind", "procedure")
        with at(day, 0):
            return shares.create_rule(**fields)

    # --- work and money ---

    def billed(
        self,
        price: str = "1000.00",
        *more: str,
        day: date = JAN,
        payer: Any = None,
        quantity: int = 1,
        kind: str = "procedure",
        service: Any = None,
        discount: str | None = None,
    ) -> Invoice:
        services = [service] if service else [fin.priced(kind, p) for p in (price, *more)]
        with at(day):
            visit = fin.visit(payer_obj=payer)
            fin.order(visit, self.admin, *services, quantity=quantity)
            draft = billing.create_draft_invoice(visit, self.admin)
            if discount is not None:
                billing.apply_discount(
                    some(draft.lines.first()),
                    actor=self.admin,
                    amount=D(discount),
                    reason=b.reason("discount"),
                )
            return billing.approve_invoice(draft, actor=self.admin)

    def pays(
        self, invoice: Invoice, amount: str | None = None, *, day: date = JAN, method: str = "cash"
    ) -> Payment:
        total = D(amount) if amount is not None else invoice.patient_total
        extra: dict[str, Any] = (
            {
                "bank": Bank.objects.get(code="BOK"),
                "reference": f"R{b.n()}",
                "transfer_date": day,
            }
            if method == "bank_transfer"
            else {}
        )
        with at(day, 11):
            return pay.record_payment(
                self.shift,
                invoice.patient,
                method,
                total,
                actor=self.admin,
                allocations=[(invoice, total)],
                **extra,
            )

    def performs(self, invoice: Invoice, *, by: Any = None, day: date = JAN) -> list[ServiceLine]:
        """Every line done by ``by`` (default: the doctor), under an authorization if unpaid."""
        actor: User = (by or self.doctor).user if not isinstance(by, User) else by
        done = []
        with at(day, 12):
            for il in invoice.lines.order_by("line_no"):
                line = ServiceLine.objects.get(pk=il.service_line_id)
                if orders.needs_authorization(line):
                    orders.authorize_perform_first(
                        [line],
                        actor=self.admin,
                        reason=b.reason("perform_first"),
                        note="allowed",
                    )
                done.append(orders.perform_line(line, actor))
        return done

    def work(self, price: str = "1000.00", *more: str, day: date = JAN, **kw: Any) -> Invoice:
        """Billed, paid in cash and performed by the doctor on ``day``."""
        by = kw.pop("by", None)
        invoice = self.billed(price, *more, day=day, **kw)
        if invoice.patient_total:
            self.pays(invoice, day=day)
        self.performs(invoice, by=by, day=day)
        return invoice

    def credits(
        self, invoice: Invoice, units: int = 1, *, day: date, line: int = 1, rebill: bool = False
    ) -> CreditNote:
        with at(day, 13):
            note = billing.create_credit_note(
                invoice,
                [(InvoiceLine.objects.get(invoice=invoice, line_no=line), units)],
                actor=self.admin,
                reason=b.reason("credit_note"),
                note="returned",
            )
            return billing.approve_credit_note(
                note, actor=self.accountant, rebill=rebill
            ).credit_note

    # --- statements ---

    def draft(self, month: date = JAN, *, on: date | None = None, doctor: Any = None) -> Any:
        with at(on or next_month(month)):
            return shares.prepare_statement(doctor or self.doctor, month, actor=self.accountant)

    def approved(self, month: date = JAN, *, doctor: Any = None) -> DoctorStatement:
        statement = self.draft(month, doctor=doctor)
        return self.approve(statement, month)

    def approve(self, statement: DoctorStatement, month: date = JAN, **kw: Any) -> DoctorStatement:
        with at(next_month(month)):
            return shares.approve_statement(
                statement.pk,
                actor=kw.pop("actor", self.manager),
                seen_net=kw.pop("seen", statement.net),
            )


def next_month(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def some[T](value: T | None) -> T:
    assert value is not None
    return value


def shares_of(statement: DoctorStatement) -> list[Decimal]:
    return [line.share for line in statement.lines.order_by("line_no")]


def only_line(statement: DoctorStatement) -> StatementLine:
    return statement.lines.get()
