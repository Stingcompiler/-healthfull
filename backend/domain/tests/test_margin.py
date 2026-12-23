"""Cost against selling price (ADR 0032): what each number means and what is never claimed."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import DomainError
from domain.margin import (
    Billed,
    Given,
    PriceStatus,
    SaleShare,
    blended_cost,
    check_price,
    cost_of,
    margin_percent,
    markup_percent,
    reference_cost,
    settle_sale,
    suggested_price,
)
from domain.money import ZERO, is_money, q

D = Decimal
prices = st.decimals(min_value=0, max_value=D("1000000"), places=2)
costs = st.decimals(min_value=0, max_value=D("1000000"), places=4)
real_costs = st.decimals(min_value=D("0.0001"), max_value=D("1000000"), places=4)
markups = st.decimals(min_value=D("0.01"), max_value=D("1000"), places=2)
steps = st.sampled_from([D(s) for s in ("0.01", "1", "5", "10", "50", "100", "500", "1000")])


# --- one price against one cost ------------------------------------------------------------


def test_margin_is_of_the_price_and_markup_is_of_the_cost() -> None:
    check = check_price(D("100.00"), D("80.0000"))
    assert (check.status, check.profit) == (PriceStatus.OK, D("20.0000"))
    assert (check.margin_percent, check.markup_percent) == (D("20.0"), D("25.0"))


@pytest.mark.parametrize(
    ("price", "cost", "status"),
    [
        (None, D(5), PriceStatus.NO_PRICE),
        (None, None, PriceStatus.NO_PRICE),
        (D(5), None, PriceStatus.NO_COST),
        (D(5), D(0), PriceStatus.NO_COST),
        (D(0), None, PriceStatus.NO_COST),
        (D(0), D(5), PriceStatus.ZERO_PRICE),
    ],
)
def test_what_is_missing_is_said_and_never_a_percentage(price, cost, status) -> None:
    check = check_price(price, cost, D(20))
    assert check.status is status
    assert check.margin_percent is None
    assert check.markup_percent is None


def test_a_price_equal_to_the_cost_is_a_real_zero_and_not_below_it() -> None:
    check = check_price(D("12.50"), D("12.5000"))
    assert (check.status, check.margin_percent, check.markup_percent) == (
        PriceStatus.OK,
        D("0.0"),
        D("0.0"),
    )
    assert check_price(D("12.50"), D("12.5000"), D(1)).status is PriceStatus.BELOW_TARGET


def test_a_hair_below_cost_is_below_cost_even_when_the_percentage_rounds_to_zero() -> None:
    check = check_price(D("999.99"), D("1000.0000"))
    assert check.status is PriceStatus.BELOW_COST
    assert str(check.margin_percent) == "0.0"  # never "-0.0"


@given(prices, costs, st.none() | markups)
def test_check_price_is_total_and_consistent(price, cost, target) -> None:
    check = check_price(price, cost, target)
    if cost == 0:
        assert check.status is PriceStatus.NO_COST
        return
    assert check.profit == price - cost
    assert (check.status is PriceStatus.BELOW_COST) == (0 < price < cost)
    if price > 0:
        assert check.margin_percent is not None
        assert check.margin_percent <= 100
        assert check.markup_percent is not None
        assert check.markup_percent >= -100
        # The two agree on the direction.
        assert (check.margin_percent > 0) <= (price > cost)
        assert (check.markup_percent < 0) <= (price < cost)


def test_the_reference_cost_is_the_dearest_of_what_is_known() -> None:
    assert reference_cost(D(5), D(8)) == D(8)
    assert reference_cost(D(9), D(8)) == D(9)
    assert reference_cost(None, D(8)) == D(8)
    assert reference_cost(D(9), D(0)) == D(9)
    assert reference_cost(D(0), None) is None


@pytest.mark.parametrize("bad", [D(-1), D("NaN")])
def test_a_cost_is_never_negative_or_unknown_garbage(bad) -> None:
    with pytest.raises(DomainError) as exc:
        check_price(D(5), bad)
    assert exc.value.code == "INVALID_COST"
    with pytest.raises(TypeError):
        check_price(D(5), 1.5)  # type: ignore[arg-type]
    with pytest.raises(DomainError):
        check_price(D("5.001"), D(1))


# --- suggested prices ----------------------------------------------------------------------


def test_suggested_price_rounds_up_to_the_note() -> None:
    assert suggested_price(D("81.2500"), D(30), D("0.01")) == D("105.63")
    assert suggested_price(D("81.2500"), D(30), D(5)) == D("110.00")
    assert suggested_price(D(100), D(20), D(10)) == D("120.00")  # exact stays


@given(real_costs, markups, steps)
def test_a_suggested_price_always_meets_the_target_by_less_than_a_step(cost, markup, step) -> None:
    price = suggested_price(cost, markup, step)
    assert is_money(price)
    assert price % step == 0
    exact = cost * (100 + markup) / 100
    assert exact <= price < exact + step
    assert check_price(price, cost, markup).status is PriceStatus.OK


@pytest.mark.parametrize("markup", [D(0), D(-5), D("1000.01"), D("NaN")])
def test_a_markup_outside_the_range_is_refused(markup) -> None:
    with pytest.raises(DomainError) as exc:
        suggested_price(D(10), markup, D(1))
    assert exc.value.code == "INVALID_PERCENT"


def test_no_price_is_suggested_from_no_cost() -> None:
    with pytest.raises(DomainError) as exc:
        suggested_price(D(0), D(20), D(1))
    assert exc.value.code == "INVALID_COST"


# --- a batch received again ----------------------------------------------------------------


def test_blended_cost_averages_what_is_on_hand_with_what_came() -> None:
    assert blended_cost(10, D("2.0000"), 30, D("4.0000")) == D("3.5000")
    assert blended_cost(0, D(2), 30, D(4)) == D(4)
    assert blended_cost(10, D(0), 30, D(4)) == D(4)  # the old units had no cost
    assert blended_cost(10, D(2), 30, D(0)) == D(2)  # bonus units
    assert blended_cost(10, D(2), 0, D(4)) == D(2)


@given(st.integers(0, 10**6), costs, st.integers(0, 10**6), costs)
def test_blended_cost_stays_between_the_two(on_hand, old, received, new) -> None:
    result = blended_cost(on_hand, old, received, new)
    assert min(old, new) <= result <= max(old, new)
    assert result == result.quantize(D("0.0001"))


# --- the margin of a sale ------------------------------------------------------------------


def test_only_units_given_are_sold_and_two_batches_carry_their_own_cost() -> None:
    [share] = settle_sale([Given(4, D(10)), Given(2, D(13))], [Billed(10, D("200.00"))])
    assert share == SaleShare(6, D("120.00"), D("66.00"), D("0.00"))
    assert margin_percent(share.sales, share.cost) == D("45.0")


def test_a_credit_note_of_units_never_given_takes_nothing_back() -> None:
    before = settle_sale([Given(6, D(10))], [Billed(10, D("200.00"))])
    after = settle_sale([Given(6, D(10))], [Billed(10, D("200.00"), 4, D("80.00"))])
    assert before == after


def test_credited_and_not_returned_is_a_loss_and_returned_is_nothing() -> None:
    billed = [Billed(6, D("120.00"), 6, D("120.00"))]
    assert settle_sale([Given(6, D(10))], billed) == [SaleShare(0, ZERO, D("60.00"), ZERO)]
    assert settle_sale([Given(6, D(10), 6)], billed) == [SaleShare(0, ZERO, ZERO, ZERO)]


def test_a_corrected_line_hands_the_cost_to_the_line_that_replaced_it() -> None:
    shares = settle_sale(
        [Given(6, D(10))], [Billed(6, D("120.00"), 6, D("120.00")), Billed(6, D("90.00"))]
    )
    assert shares == [SaleShare(), SaleShare(6, D("90.00"), D("60.00"), ZERO)]


def test_money_of_units_without_a_cost_is_set_apart() -> None:
    [share] = settle_sale([Given(3, D(10)), Given(3, D(0))], [Billed(6, D("120.00"))])
    assert share == SaleShare(6, D("60.00"), D("30.00"), D("60.00"))
    assert margin_percent(ZERO, ZERO) is None
    assert markup_percent(ZERO, D(5)) is None


def test_nothing_given_or_billed_is_nothing() -> None:
    assert settle_sale([], [Billed(6, D("120.00"))]) == [SaleShare()]
    assert settle_sale([Given(3, D(10))], []) == []


def test_impossible_quantities_are_refused() -> None:
    for make in (
        lambda: Given(2, D(1), 3),
        lambda: Given(-1, D(1)),
        lambda: Billed(0, ZERO),
        lambda: Billed(2, ZERO, 3),
        lambda: blended_cost(-1, D(1), 1, D(1)),
    ):
        with pytest.raises(DomainError) as exc:
            make()
        assert exc.value.code == "INVALID_QUANTITY"


@st.composite
def givens(draw: st.DrawFn) -> list[Given]:
    out = []
    for _ in range(draw(st.integers(1, 4))):
        units = draw(st.integers(1, 500))
        out.append(Given(units, draw(st.none() | costs), draw(st.integers(0, units))))
    return out


@st.composite
def billings(draw: st.DrawFn) -> list[Billed]:
    out = []
    for _ in range(draw(st.integers(1, 3))):
        units = draw(st.integers(1, 500))
        net = draw(prices)
        credited = draw(st.integers(0, units))
        out.append(Billed(units, net, credited, q(net * credited / units)))
    return out


@given(givens(), billings())
def test_no_money_and_no_cost_is_lost_or_invented(given_, billed) -> None:
    shares = settle_sale(given_, billed)
    assert len(shares) == len(billed)
    assert sum(s.cost for s in shares) == sum(cost_of(g) for g in given_)
    for share, b in zip(shares, billed, strict=True):
        assert 0 <= share.units <= b.units - b.credited_units
        total = share.sales + share.sales_without_cost
        assert 0 <= total <= b.net - b.credited_net
        if share.units == b.units - b.credited_units and share.units:
            assert total == b.net - b.credited_net  # a line given in full counts in full


@given(givens(), billings())
def test_returning_everything_leaves_no_cost(given_, billed) -> None:
    everything = [Given(g.units, g.unit_cost, g.units) for g in given_]
    assert sum(s.cost for s in settle_sale(everything, billed)) == 0


@given(givens())
def test_cost_of_a_dispense_is_never_negative(given_) -> None:
    for g in given_:
        assert is_money(cost_of(g))
        assert cost_of(g) >= 0
        kept = (g.units - g.returned) * (g.unit_cost or ZERO)
        assert abs(cost_of(g) - kept) <= D("0.01")
