"""Supplier debts, money paid out of the center, and the operating result (ADR 0036).

* A supplier's account is a list of entries: what the center owes is positive (an opening
  balance, a posted receipt), what lowers it is negative (a payment, goods sent back). Entries
  never change. Negative ones are *matched* to the debts they settle; what is left of a debt is
  open, what is left of a payment is an advance with the supplier.
* A debt is never settled for more than it is, and a payment never settles more than it is.
* Money leaves by voucher: requested, approved, paid. Whoever may approve may approve their own
  request, up to the limit the center sets; above it a second person must.
* Goods sent back are worth what they cost on their receipt. Returning a line in parts takes back
  exactly its total, so splits never lose a piaster.
* The operating result is sales billed less the cost of the goods given, the doctors' shares, the
  expenses paid, and money lost on payers and drawers.

Error codes: ``SUPPLIER_DEBT_OVERPAID``, ``SUPPLIER_CREDIT_OVERUSED``, ``SUPPLIER_ADVANCE_CONFIRM``,
``VOUCHER_BILLS_DUPLICATE``, ``VOUCHER_SECOND_APPROVER``, ``VOUCHER_NOT_REQUESTED``,
``VOUCHER_NOT_APPROVED``, ``VOUCHER_NOT_PAID``, ``VOUCHER_REVERSED``, ``RETURN_EXCEEDS_RECEIPT``,
``DOCTOR_STATEMENT_OVERPAID``, ``INVALID_AMOUNT``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from domain.errors import DomainError
from domain.money import ZERO, q, require_non_negative, require_positive

__all__ = [
    "AGE_BUCKETS",
    "Aging",
    "OpenItem",
    "OperatingResult",
    "Plan",
    "VoucherStatus",
    "age_bucket",
    "aging",
    "match_oldest_first",
    "needs_second_person",
    "plan_payment",
    "require_approver",
    "require_reversible",
    "require_transition",
    "require_within_due",
    "returned_value",
    "share_percent",
]


# --- a supplier's open items ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OpenItem:
    """A debt (or a payment) and what is still open of it."""

    id: int
    dated: date
    open: Decimal

    def __post_init__(self) -> None:
        require_non_negative(self.open, "open")


@dataclass(frozen=True, slots=True)
class Plan:
    """How a payment is spread: ``settles`` is (debt id, amount); the rest is an advance."""

    settles: tuple[tuple[int, Decimal], ...]
    advance: Decimal


def _oldest_first(items: Iterable[OpenItem]) -> list[OpenItem]:
    return sorted(items, key=lambda i: (i.dated, i.id))


def plan_payment(
    amount: Decimal,
    debts: Iterable[OpenItem],
    chosen: Sequence[tuple[int, Decimal]] | None = None,
    *,
    allow_advance: bool = False,
) -> Plan:
    """Spread ``amount`` over the supplier's open debts.

    ``chosen`` names the debts and how much of each; without it the oldest debts are settled
    first. What settles no debt is an advance, taken only when the payer said so: a sum typed
    wrong must not quietly become one.

    Raises:
        DomainError: ``SUPPLIER_DEBT_OVERPAID`` (more than a debt has open, or a debt that is
            not open), ``VOUCHER_BILLS_DUPLICATE``, ``SUPPLIER_ADVANCE_CONFIRM``,
            ``INVALID_AMOUNT``.
    """
    total = require_positive(amount, "amount")
    items = {d.id: d for d in debts}
    if chosen is None:
        settles, left = [], total
        for debt in _oldest_first(items.values()):
            part = min(debt.open, left)
            if part > 0:
                settles.append((debt.id, part))
                left -= part
    else:
        if len({debt_id for debt_id, _ in chosen}) != len(chosen):
            raise DomainError("VOUCHER_BILLS_DUPLICATE", "A debt is chosen twice")
        settles, left = [], total
        for debt_id, part in chosen:
            value = require_positive(part, "amount")
            still = items[debt_id].open if debt_id in items else ZERO
            if value > still:
                raise DomainError(
                    "SUPPLIER_DEBT_OVERPAID",
                    "More than what is still owed on this debt",
                    entry_id=debt_id,
                    open=str(still),
                    amount=str(value),
                )
            settles.append((debt_id, value))
            left -= value
        if left < 0:
            raise DomainError(
                "INVALID_AMOUNT",
                "The chosen debts add up to more than the payment",
                field="amount",
                value=str(total),
            )
    if left > 0 and not allow_advance:
        raise DomainError(
            "SUPPLIER_ADVANCE_CONFIRM",
            "Part of this payment settles no debt; confirm it is an advance",
            advance=str(left),
        )
    return Plan(tuple(settles), left)


def match_oldest_first(
    credits_: Iterable[OpenItem], debts: Iterable[OpenItem]
) -> list[tuple[int, int, Decimal]]:
    """Settle open debts from open payments and returns, both oldest first: (debt id, credit
    id, amount). Nothing is matched beyond what is open on either side."""
    out: list[tuple[int, int, Decimal]] = []
    waiting = [c for c in _oldest_first(credits_) if c.open > 0]
    left = {c.id: c.open for c in waiting}
    for debt in _oldest_first(debts):
        owed = debt.open
        while owed > 0 and waiting:
            credit = waiting[0].id
            part = min(owed, left[credit])
            out.append((debt.id, credit, part))
            owed -= part
            left[credit] -= part
            if left[credit] == 0:
                waiting.pop(0)
    return out


# --- the age of debts ----------------------------------------------------------------------

#: Aging buckets with inclusive upper bounds in days; the last is open-ended.
AGE_BUCKETS: tuple[tuple[str, int | None], ...] = (
    ("days_0_30", 30),
    ("days_31_60", 60),
    ("days_61_90", 90),
    ("days_over_90", None),
)


def age_bucket(days: int) -> str:
    """The bucket of a debt ``days`` old (a debt dated later counts as new)."""
    for key, upper in AGE_BUCKETS:
        if upper is None or days <= upper:
            return key
    raise AssertionError("the last bucket is open-ended")  # pragma: no cover


@dataclass(frozen=True, slots=True)
class Aging:
    """Open debts by age; ``total`` is their sum whatever the buckets."""

    buckets: Mapping[str, Decimal]
    oldest_days: int | None

    @property
    def total(self) -> Decimal:
        return sum(self.buckets.values(), ZERO)


def aging(debts: Iterable[OpenItem], today: date) -> Aging:
    """Age counts from the day of the debt to ``today``, the center's calendar day."""
    buckets = {key: ZERO for key, _ in AGE_BUCKETS}
    oldest: int | None = None
    for debt in debts:
        if debt.open == 0:
            continue
        days = max((today - debt.dated).days, 0)
        buckets[age_bucket(days)] += debt.open
        oldest = days if oldest is None else max(oldest, days)
    return Aging(buckets, oldest)


# --- goods sent back ------------------------------------------------------------------------


def returned_value(
    line_total: Decimal, received: int, returned_before: int, returning: int
) -> Decimal:
    """What ``returning`` units of a receipt line are worth, by its own total.

    Cumulative rounding: whatever the parts, returning the whole line gives back exactly
    ``line_total``.

    Raises:
        DomainError: ``RETURN_EXCEEDS_RECEIPT`` when more units would go back than came.
    """
    total = require_non_negative(line_total, "line_total")
    if returning < 1:
        raise DomainError("INVALID_QUANTITY", "Return at least one unit", field="quantity")
    if returned_before < 0 or returned_before + returning > received:
        raise DomainError(
            "RETURN_EXCEEDS_RECEIPT",
            "More units than the receipt brought",
            available=max(received - returned_before, 0),
        )
    after = q(total * (returned_before + returning) / received)
    return after - q(total * returned_before / received)


# --- vouchers -------------------------------------------------------------------------------


class VoucherStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    PAID = "paid"
    REJECTED = "rejected"


_FORWARD: Mapping[VoucherStatus, frozenset[VoucherStatus]] = {
    VoucherStatus.REQUESTED: frozenset({VoucherStatus.APPROVED, VoucherStatus.REJECTED}),
    VoucherStatus.APPROVED: frozenset({VoucherStatus.PAID, VoucherStatus.REJECTED}),
    VoucherStatus.PAID: frozenset(),
    VoucherStatus.REJECTED: frozenset(),
}

_REFUSAL: Mapping[VoucherStatus, tuple[str, str]] = {
    VoucherStatus.APPROVED: ("VOUCHER_NOT_REQUESTED", "The voucher is not awaiting approval"),
    VoucherStatus.PAID: ("VOUCHER_NOT_APPROVED", "Only an approved voucher is paid"),
    VoucherStatus.REJECTED: ("VOUCHER_NOT_REQUESTED", "The voucher is already settled"),
}


def require_transition(current: VoucherStatus, target: VoucherStatus) -> None:
    """A voucher only moves forward; a paid or rejected one is final."""
    if target not in _FORWARD[current]:
        code, message = _REFUSAL.get(target, ("VOUCHER_NOT_REQUESTED", "Not a step forward"))
        raise DomainError(code, message, status=str(current))


def require_reversible(status: VoucherStatus, *, reversed_: bool) -> None:
    """Only money that left can come back, and only once."""
    if status is not VoucherStatus.PAID:
        raise DomainError("VOUCHER_NOT_PAID", "Only a paid voucher is reversed", status=str(status))
    if reversed_:
        raise DomainError("VOUCHER_REVERSED", "The voucher was already reversed")


def needs_second_person(amount: Decimal, limit: Decimal | None) -> bool:
    """Whether a second person must approve: only above the center's limit (None = no limit)."""
    return limit is not None and require_positive(amount, "amount") > limit


def require_approver(
    *, requester_id: int, approver_id: int, amount: Decimal, limit: Decimal | None
) -> None:
    """Refuse a person's approval of their own voucher above the limit.

    Raises:
        DomainError: ``VOUCHER_SECOND_APPROVER``.
    """
    if approver_id == requester_id and needs_second_person(amount, limit):
        raise DomainError(
            "VOUCHER_SECOND_APPROVER",
            "Someone else must approve a voucher above the limit",
            limit=str(limit),
        )


def require_within_due(amount: Decimal, *, due: Decimal, taken: Decimal) -> Decimal:
    """What is left of a doctor's statement after this payment.

    ``due`` is what the approved statement owes; ``taken`` what is already paid or waiting to
    be paid on it.

    Raises:
        DomainError: ``DOCTOR_STATEMENT_OVERPAID``.
    """
    left = require_non_negative(due, "due") - require_non_negative(taken, "taken")
    if require_positive(amount, "amount") > left:
        raise DomainError(
            "DOCTOR_STATEMENT_OVERPAID",
            "More than what is still due on this statement",
            open=str(max(left, ZERO)),
            amount=str(amount),
        )
    return left - amount


def share_percent(part: Decimal, whole: Decimal) -> Decimal | None:
    """``part`` as a percentage of ``whole``, one decimal; ``None`` without a positive whole."""
    if whole <= 0:
        return None
    value = (part * 100 / whole).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return abs(value) if value == 0 else value  # never "-0.0"


# --- the operating result -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OperatingResult:
    """What a period earned. Every figure is an amount in its own direction: revenue is
    earned, the rest is spent (negative when corrections exceed it)."""

    revenue: Decimal = ZERO
    cost_of_goods: Decimal = ZERO
    doctor_shares: Decimal = ZERO
    expenses: Decimal = ZERO
    write_offs: Decimal = ZERO
    #: Drawer shortages less overages.
    cash_short: Decimal = ZERO

    @property
    def gross_result(self) -> Decimal:
        return self.revenue - self.cost_of_goods

    @property
    def spent(self) -> Decimal:
        return self.doctor_shares + self.expenses + self.write_offs + self.cash_short

    @property
    def result(self) -> Decimal:
        return self.gross_result - self.spent

    def __add__(self, other: OperatingResult) -> OperatingResult:
        return OperatingResult(
            self.revenue + other.revenue,
            self.cost_of_goods + other.cost_of_goods,
            self.doctor_shares + other.doctor_shares,
            self.expenses + other.expenses,
            self.write_offs + other.write_offs,
            self.cash_short + other.cash_short,
        )
