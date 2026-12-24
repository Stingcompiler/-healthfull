"""Doctor fee share (ADR 0035): which rule governs, what a line earns, what a statement says."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from domain.doctor_share import (
    SHARE_KINDS,
    LineMoney,
    RuleBook,
    ShareBasis,
    ShareMethod,
    ShareRule,
    Terms,
    check_new_rule,
    check_rule_cancel,
    check_rule_end,
    earned,
    entitlement,
    fill_in_order,
    month_end,
    month_start,
    next_month,
    require_independent_approver,
    require_period_over,
    statement_totals,
)
from domain.errors import DomainError
from domain.ledger import CHART, Account, post_doctor_share
from domain.money import ZERO, is_money
from domain.tests.strategies import amounts, percents

D = Decimal
DAY = date(2026, 11, 10)
TODAY = date(2026, 12, 23)
KIND_OF_SERVICE = {1: "consultation", 2: "consultation", 3: "procedure", 4: "lab"}


def percent(value: str = "40", basis: ShareBasis = ShareBasis.BILLED) -> Terms:
    return Terms(ShareMethod.PERCENT, basis, percent=D(value))


def fixed(value: str = "500", basis: ShareBasis = ShareBasis.BILLED) -> Terms:
    return Terms(ShareMethod.FIXED, basis, amount=D(value))


def rule(
    pk: int = 1,
    *,
    doctor: int | None = None,
    service: int | None = None,
    kind: str = "consultation",
    start: date = DAY,
    end: date | None = None,
    terms: Terms | None = None,
) -> ShareRule:
    return ShareRule(pk, kind, terms or percent(), start, end, doctor, service)


def code(excinfo: pytest.ExceptionInfo[DomainError]) -> str:
    return excinfo.value.code


# --- strategies ------------------------------------------------------------------------------

terms = st.builds(
    lambda basis, value: Terms(ShareMethod.PERCENT, basis, percent=value),
    st.sampled_from(ShareBasis),
    percents,
) | st.builds(
    lambda basis, value: Terms(ShareMethod.FIXED, basis, amount=value),
    st.sampled_from(ShareBasis),
    amounts,
)


@st.composite
def line_money(draw: st.DrawFn) -> LineMoney:
    net = draw(amounts)
    return LineMoney(
        draw(st.integers(0, 30)), net, draw(st.decimals(min_value=0, max_value=net, places=2))
    )


@st.composite
def rules(draw: st.DrawFn, pk: int = 1) -> ShareRule:
    service = draw(st.none() | st.sampled_from(sorted(KIND_OF_SERVICE)))
    kind = KIND_OF_SERVICE[service] if service else draw(st.sampled_from(sorted(SHARE_KINDS)))
    start = DAY + timedelta(days=draw(st.integers(0, 30)))
    length = draw(st.none() | st.integers(0, 20))
    return rule(
        pk,
        doctor=draw(st.none() | st.integers(1, 2)),
        service=service,
        kind=kind,
        start=start,
        end=None if length is None else start + timedelta(days=length),
    )


@st.composite
def rule_sets(draw: st.DrawFn) -> list[ShareRule]:
    """Rules added one by one, the overlapping ones left out, as the service does."""
    kept: list[ShareRule] = []
    for pk in range(1, draw(st.integers(1, 8)) + 1):
        new = draw(rules(pk))
        if not any(o.reach == new.reach and new.meets(o.starts_on, o.ends_on) for o in kept):
            kept.append(new)
    return kept


# --- earning ---------------------------------------------------------------------------------


@given(terms, line_money())
def test_the_share_is_within_the_money_it_is_taken_from(t: Terms, m: LineMoney) -> None:
    got = earned(t, m)
    assert is_money(got.share)
    assert is_money(got.base)
    assert ZERO <= got.share <= got.base <= m.net
    assert got.share + got.center == got.base
    assert got.base == (m.net if t.basis is ShareBasis.BILLED else m.collected)


@given(terms, line_money())
def test_fully_collected_earns_what_billed_earns(t: Terms, m: LineMoney) -> None:
    whole = LineMoney(m.units, m.net, m.net)
    assert earned(t, whole).share == entitlement(t, m)
    nothing = LineMoney(m.units, m.net, ZERO)
    if t.basis is ShareBasis.COLLECTED:
        assert earned(t, nothing).share == ZERO


@given(terms, line_money(), st.data())
def test_more_money_never_earns_less(t: Terms, m: LineMoney, data: st.DataObject) -> None:
    less = data.draw(st.decimals(min_value=0, max_value=m.collected, places=2))
    assert earned(t, LineMoney(m.units, m.net, less)).share <= earned(t, m).share


@given(terms, st.lists(line_money(), min_size=1, max_size=6))
def test_statement_lines_add_up_to_the_running_total(t: Terms, states: list[LineMoney]) -> None:
    """However the money of a line moved, its statement lines sum to what it earns now, and a
    line whose money was all taken back has given nothing."""
    given_so_far = ZERO
    lines = []
    for state in [*states, LineMoney(0, ZERO, ZERO)]:
        change = earned(t, state).share - given_so_far
        lines.append(change)
        given_so_far += change
        assert given_so_far == earned(t, state).share
    assert sum(lines, ZERO) == ZERO


def test_the_examples_of_the_guide() -> None:
    visit = LineMoney(1, D("10000.00"), D("4000.00"))
    assert earned(percent("40"), visit).share == D("4000.00")
    assert earned(percent("40", ShareBasis.COLLECTED), visit).share == D("1600.00")
    assert earned(fixed("3000", ShareBasis.COLLECTED), visit).share == D("1200.00")
    free = LineMoney(1, ZERO, ZERO)
    for t in (percent(), fixed(), fixed(basis=ShareBasis.COLLECTED)):
        assert earned(t, free).share == ZERO  # a free follow-up earns nothing
    assert earned(fixed("3000"), LineMoney(2, D("5000.00"), ZERO)).share == D("5000.00")


@pytest.mark.parametrize(
    "bad",
    [
        {"units": -1, "net": D("1.00"), "collected": ZERO},
        {"units": 1, "net": D("1.00"), "collected": D("1.01")},
        {"units": 1, "net": D("-1.00"), "collected": ZERO},
    ],
)
def test_impossible_money_is_refused(bad: dict[str, object]) -> None:
    with pytest.raises(DomainError):
        LineMoney(**bad)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("method", "pct", "amount"),
    [
        (ShareMethod.PERCENT, None, None),
        (ShareMethod.PERCENT, D("100.01"), None),
        (ShareMethod.PERCENT, D("-1"), None),
        (ShareMethod.PERCENT, D("10.005"), None),
        (ShareMethod.PERCENT, D("10"), D("5.00")),
        (ShareMethod.FIXED, None, None),
        (ShareMethod.FIXED, D("10"), D("5.00")),
        (ShareMethod.FIXED, None, D("-5.00")),
    ],
)
def test_terms_are_complete_and_sane(
    method: ShareMethod, pct: Decimal | None, amount: Decimal | None
) -> None:
    with pytest.raises(DomainError):
        Terms(method, ShareBasis.BILLED, percent=pct, amount=amount)


@given(st.lists(amounts, max_size=8), amounts)
def test_money_fills_lines_in_order(dues: list[Decimal], received: Decimal) -> None:
    filled = fill_in_order(dues, received)
    assert sum(filled, ZERO) == min(received, sum(dues, ZERO))
    assert all(ZERO <= part <= due for part, due in zip(filled, dues, strict=True))
    # A line holds money only when every line before it is full.
    for (a, due), (b, _) in pairwise(zip(filled, dues, strict=True)):
        assert b == ZERO or a == due


def test_fill_ignores_a_net_below_zero() -> None:
    assert fill_in_order([D("5.00")], D("-3.00")) == [ZERO]


# --- rules -----------------------------------------------------------------------------------


@given(rule_sets(), st.integers(1, 3), st.sampled_from(sorted(KIND_OF_SERVICE)), st.integers(0, 60))
def test_exactly_one_rule_governs(
    book: list[ShareRule], doctor: int, service: int, offset: int
) -> None:
    """The book answers with the single strongest rule among those that match the line."""
    day = DAY + timedelta(days=offset)
    kind = KIND_OF_SERVICE[service]
    matching = [
        r
        for r in book
        if r.in_force(day)
        and r.doctor_id in (None, doctor)
        and (r.service_id == service if r.service_id else r.kind == kind)
    ]
    found = RuleBook(book).find(doctor_id=doctor, service_id=service, kind=kind, day=day)
    if not matching:
        assert found is None
        return
    best = max(r.rank for r in matching)
    assert [r for r in matching if r.rank == best] == [found]


def test_doctor_comes_before_service_before_kind() -> None:
    everyone_kind = rule(1)
    everyone_service = rule(2, service=1)
    his_kind = rule(3, doctor=7)
    his_service = rule(4, doctor=7, service=1)

    def of(*book: ShareRule) -> int:
        found = RuleBook(book).find(doctor_id=7, service_id=1, kind="consultation", day=DAY)
        assert found is not None
        return found.id

    assert of(everyone_kind) == 1
    assert of(everyone_kind, everyone_service) == 2
    assert of(everyone_kind, everyone_service, his_kind) == 3
    assert of(everyone_kind, everyone_service, his_kind, his_service) == 4


def test_a_book_with_overlapping_rules_is_refused() -> None:
    with pytest.raises(DomainError) as e:
        RuleBook([rule(1, end=DAY), rule(2, start=DAY)])
    assert code(e) == "SHARE_RULE_OVERLAP"
    RuleBook([rule(1, end=DAY), rule(2, start=DAY + timedelta(days=1))])
    assert not RuleBook([])


@given(rule_sets(), rules(99), st.integers(1, 2), st.sampled_from(sorted(KIND_OF_SERVICE)))
def test_a_new_rule_never_changes_what_was_earned(
    book: list[ShareRule], new: ShareRule, doctor: int, service: int
) -> None:
    """Whatever rule is accepted, every day up to today that had a rule keeps that rule."""
    today = DAY + timedelta(days=20)
    try:
        check_new_rule(new, book, today=today)
    except DomainError:
        assume(False)
    before, after = RuleBook(book), RuleBook([*book, new])
    for offset in range(21):
        line = {
            "doctor_id": doctor,
            "service_id": service,
            "kind": KIND_OF_SERVICE[service],
            "day": DAY + timedelta(days=offset),
        }
        old = before.find(**line)  # type: ignore[arg-type]
        assert old is None or after.find(**line) == old  # type: ignore[arg-type]


def test_backdating_rules() -> None:
    weak = rule(1, start=date(2026, 12, 1))
    with pytest.raises(DomainError) as e:
        check_new_rule(rule(2, doctor=7, start=TODAY), [weak], today=TODAY)
    assert code(e) == "SHARE_RULE_CHANGES_EARNED"
    check_new_rule(rule(2, doctor=7, start=TODAY + timedelta(days=1)), [weak], today=TODAY)
    # Another kind of service, or a rule the old one outranks, takes nothing away.
    check_new_rule(rule(2, doctor=7, kind="lab", start=TODAY), [weak], today=TODAY)
    check_new_rule(rule(2, start=TODAY), [rule(1, doctor=7)], today=TODAY)
    # A first rule may start earlier, but not in a month already approved.
    first = rule(1, start=date(2026, 12, 1))
    check_new_rule(first, [], today=TODAY, closed_through=date(2026, 11, 30))
    with pytest.raises(DomainError) as e:
        check_new_rule(first, [], today=TODAY, closed_through=date(2026, 12, 31))
    assert code(e) == "SHARE_RULE_PERIOD_CLOSED"


def test_ending_and_cancelling() -> None:
    running = rule(1)
    check_rule_end(running, TODAY, today=TODAY)
    for last, today, expected in (
        (TODAY - timedelta(days=1), TODAY, "SHARE_RULE_END_PAST"),
        (DAY - timedelta(days=1), DAY - timedelta(days=5), "SHARE_RULE_INVALID"),
    ):
        with pytest.raises(DomainError) as e:
            check_rule_end(running, last, today=today)
        assert code(e) == expected
    with pytest.raises(DomainError) as e:
        check_rule_end(rule(1, end=DAY), TODAY, today=TODAY)
    assert code(e) == "SHARE_RULE_ENDED"
    check_rule_cancel(rule(1, start=TODAY + timedelta(days=1)), today=TODAY)
    with pytest.raises(DomainError) as e:
        check_rule_cancel(rule(1, start=TODAY), today=TODAY)
    assert code(e) == "SHARE_RULE_STARTED"


def test_a_rule_covers_a_doctors_work_only() -> None:
    for kind in ("drug", "consumable", "bed"):
        with pytest.raises(DomainError) as e:
            rule(kind=kind)
        assert code(e) == "SHARE_RULE_INVALID"
    with pytest.raises(DomainError):
        rule(end=DAY - timedelta(days=1))


# --- statements ------------------------------------------------------------------------------

signed = st.decimals(min_value=D("-100000"), max_value=D("100000"), places=2)


@given(st.lists(st.lists(signed, max_size=5), min_size=1, max_size=8))
def test_what_is_paid_and_carried_accounts_for_every_share(months: list[list[Decimal]]) -> None:
    """Over any run of months: paid - owed back = every share given. Nothing is lost when a
    statement falls below zero and nothing is taken twice."""
    previous = None
    paid = total = ZERO
    for shares in months:
        t = statement_totals(shares, previous_net=previous)
        assert t.carried_out <= 0 <= t.due
        assert t.net == t.due + t.carried_out
        paid += t.due
        total += sum(shares, ZERO)
        previous = t.net
        assert paid + t.carried_out == total


def test_months() -> None:
    assert month_start(TODAY) == date(2026, 12, 1)
    assert next_month(TODAY) == date(2027, 1, 1)
    assert month_end(date(2028, 2, 5)) == date(2028, 2, 29)
    require_period_over(date(2026, 11, 30), today=date(2026, 12, 1))
    with pytest.raises(DomainError) as e:
        require_period_over(date(2026, 12, 31), today=date(2026, 12, 31))
    assert code(e) == "DOCTOR_STATEMENT_PERIOD_OPEN"
    require_independent_approver(approver_id=1, doctor_user_id=2)
    with pytest.raises(DomainError) as e:
        require_independent_approver(approver_id=1, doctor_user_id=1)
    assert code(e) == "DOCTOR_STATEMENT_SELF_APPROVAL"


@given(signed)
def test_the_posting_is_an_expense_against_a_payable(amount: Decimal) -> None:
    draft = post_doctor_share(5, 7, amount)
    assert draft.total_debit == draft.total_credit == abs(amount)
    if amount == 0:
        assert draft.is_empty
        return
    by_account = {ln.account: ln.signed for ln in draft.lines}
    assert by_account == {Account.DOCTOR_SHARE: amount, Account.DOCTOR_PAYABLE: -amount}
    assert CHART[Account.DOCTOR_PAYABLE].normal == "credit"
