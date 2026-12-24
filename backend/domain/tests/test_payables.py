"""Supplier debts, vouchers and the operating result (ADR 0036)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain import payables as dp
from domain.errors import DomainError
from domain.money import ZERO
from domain.payables import OpenItem, OperatingResult, VoucherStatus
from domain.tests.strategies import amounts, positive_amounts

D = Decimal
DAY = date(2026, 12, 1)

items = st.lists(
    st.builds(
        OpenItem,
        id=st.integers(1, 10_000),
        dated=st.dates(date(2025, 1, 1), date(2026, 12, 31)),
        open=amounts,
    ),
    max_size=8,
    unique_by=lambda i: i.id,
)


@given(positive_amounts, items)
def test_a_payment_is_spread_whole_and_never_overpays_a_debt(
    amount: Decimal, debts: list[OpenItem]
) -> None:
    plan = dp.plan_payment(amount, debts, allow_advance=True)
    still = {d.id: d.open for d in debts}
    assert sum((a for _, a in plan.settles), plan.advance) == amount
    assert plan.advance >= 0
    assert all(0 < a <= still[i] for i, a in plan.settles)
    # An advance only once nothing is owed any more.
    assert plan.advance == max(amount - sum(still.values(), ZERO), ZERO)


@given(positive_amounts, items)
def test_oldest_debts_are_settled_first(amount: Decimal, debts: list[OpenItem]) -> None:
    plan = dp.plan_payment(amount, debts, allow_advance=True)
    order = sorted((d for d in debts if d.open), key=lambda d: (d.dated, d.id))
    paid = dict(plan.settles)
    # Every settled debt but the last is settled in full, in order of age.
    assert [i for i, _ in plan.settles] == [d.id for d in order[: len(paid)]]
    assert all(paid[d.id] == d.open for d in order[: max(len(paid) - 1, 0)])


def test_an_advance_is_said_not_guessed() -> None:
    debts = [OpenItem(1, DAY, D("100.00"))]
    with pytest.raises(DomainError) as exc:
        dp.plan_payment(D("150.00"), debts)
    assert exc.value.code == "SUPPLIER_ADVANCE_CONFIRM"
    assert exc.value.details["advance"] == "50.00"
    assert dp.plan_payment(D("150.00"), debts, allow_advance=True).advance == D("50.00")


@pytest.mark.parametrize(
    ("chosen", "code"),
    [
        ([(1, D("100.01"))], "SUPPLIER_DEBT_OVERPAID"),
        ([(9, D("1.00"))], "SUPPLIER_DEBT_OVERPAID"),
        ([(1, D("50.00")), (1, D("50.00"))], "VOUCHER_BILLS_DUPLICATE"),
        ([(1, ZERO)], "INVALID_AMOUNT"),
        ([(1, D("100.00")), (2, D("60.00"))], "INVALID_AMOUNT"),
    ],
)
def test_chosen_debts_are_checked(chosen: list[tuple[int, Decimal]], code: str) -> None:
    debts = [OpenItem(1, DAY, D("100.00")), OpenItem(2, DAY, D("60.00"))]
    with pytest.raises(DomainError) as exc:
        dp.plan_payment(D("120.00"), debts, chosen, allow_advance=True)
    assert exc.value.code == code


def test_chosen_debts_may_be_paid_in_part() -> None:
    debts = [OpenItem(1, DAY, D("100.00")), OpenItem(2, DAY, D("60.00"))]
    plan = dp.plan_payment(D("70.00"), debts, [(2, D("60.00")), (1, D("10.00"))])
    assert plan == dp.Plan(((2, D("60.00")), (1, D("10.00"))), ZERO)


@given(items, items)
def test_matching_never_exceeds_either_side(
    credits_: list[OpenItem], debts: list[OpenItem]
) -> None:
    pairs = dp.match_oldest_first(credits_, debts)
    owed = {d.id: d.open for d in debts}
    has = {c.id: c.open for c in credits_}
    assert all(a > 0 for _, _, a in pairs)
    for debt_id, total in owed.items():
        assert sum((a for d, _, a in pairs if d == debt_id), ZERO) <= total
    for credit_id, total in has.items():
        assert sum((a for _, c, a in pairs if c == credit_id), ZERO) <= total
    # Everything that can be settled is.
    matched = sum((a for _, _, a in pairs), ZERO)
    assert matched == min(sum(owed.values(), ZERO), sum(has.values(), ZERO))


@given(items, st.dates(date(2026, 1, 1), date(2027, 1, 31)))
def test_aging_splits_the_whole_debt(debts: list[OpenItem], today: date) -> None:
    out = dp.aging(debts, today)
    assert out.total == sum((d.open for d in debts), ZERO)
    ages = [max((today - d.dated).days, 0) for d in debts if d.open]
    assert out.oldest_days == (max(ages) if ages else None)


@pytest.mark.parametrize(
    ("days", "bucket"),
    [
        (-1, "days_0_30"),
        (0, "days_0_30"),
        (30, "days_0_30"),
        (31, "days_31_60"),
        (60, "days_31_60"),
        (61, "days_61_90"),
        (90, "days_61_90"),
        (91, "days_over_90"),
    ],
)
def test_age_buckets(days: int, bucket: str) -> None:
    debt = OpenItem(1, DAY - timedelta(days=days), D("5.00"))
    assert dp.aging([debt], DAY).buckets[bucket] == D("5.00")


@given(amounts, st.lists(st.integers(1, 50), min_size=1, max_size=8))
def test_returning_a_line_in_parts_gives_back_its_total(total: Decimal, parts: list[int]) -> None:
    received, before, back = sum(parts), 0, ZERO
    for units in parts:
        value = dp.returned_value(total, received, before, units)
        assert value >= 0
        back += value
        before += units
    assert back == total
    with pytest.raises(DomainError) as exc:
        dp.returned_value(total, received, before, 1)
    assert exc.value.code == "RETURN_EXCEEDS_RECEIPT"


@given(positive_amounts, st.none() | amounts, st.booleans())
def test_the_limit_asks_for_a_second_person_above_it_only(
    amount: Decimal, limit: Decimal | None, own: bool
) -> None:
    def approve() -> None:
        dp.require_approver(requester_id=1, approver_id=1 if own else 2, amount=amount, limit=limit)

    if own and limit is not None and amount > limit:
        with pytest.raises(DomainError) as exc:
            approve()
        assert exc.value.code == "VOUCHER_SECOND_APPROVER"
    else:
        approve()


def test_a_voucher_moves_forward_only() -> None:
    s = VoucherStatus
    allowed = {
        (s.REQUESTED, s.APPROVED),
        (s.REQUESTED, s.REJECTED),
        (s.APPROVED, s.PAID),
        (s.APPROVED, s.REJECTED),
    }
    for a in s:
        for b in s:
            if (a, b) in allowed:
                dp.require_transition(a, b)
            else:
                with pytest.raises(DomainError):
                    dp.require_transition(a, b)


def test_only_paid_vouchers_are_reversed_and_once() -> None:
    dp.require_reversible(VoucherStatus.PAID, reversed_=False)
    for status, done, code in (
        (VoucherStatus.APPROVED, False, "VOUCHER_NOT_PAID"),
        (VoucherStatus.PAID, True, "VOUCHER_REVERSED"),
    ):
        with pytest.raises(DomainError) as exc:
            dp.require_reversible(status, reversed_=done)
        assert exc.value.code == code


@given(amounts, st.lists(positive_amounts, max_size=8))
def test_a_statement_is_never_paid_beyond_its_due(due: Decimal, tries: list[Decimal]) -> None:
    taken = ZERO
    for amount in tries:
        if amount > due - taken:
            with pytest.raises(DomainError) as exc:
                dp.require_within_due(amount, due=due, taken=taken)
            assert exc.value.code == "DOCTOR_STATEMENT_OVERPAID"
            continue
        left = dp.require_within_due(amount, due=due, taken=taken)
        taken += amount
        assert left == due - taken
    assert taken <= due


@given(positive_amounts, positive_amounts)
def test_shares_of_a_whole(part: Decimal, whole: Decimal) -> None:
    percent = dp.share_percent(part, whole)
    assert percent is not None
    assert abs(percent * whole / 100 - part) <= whole / 1000
    assert dp.share_percent(-part, whole) == -percent
    assert dp.share_percent(part, ZERO) is None


results = st.builds(OperatingResult, amounts, amounts, amounts, amounts, amounts, amounts)


@given(results, results)
def test_periods_add_up(a: OperatingResult, b: OperatingResult) -> None:
    assert (a + b).result == a.result + b.result
    assert a.result == a.revenue - a.cost_of_goods - a.doctor_shares - a.expenses - (
        a.write_offs + a.cash_short
    )
    assert a.gross_result - a.spent == a.result
