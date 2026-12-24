"""Stock on hold is owned but never given (ADR 0037)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain import batch_hold
from domain.audit import Approval
from domain.errors import DomainError
from domain.stock import BatchStock, Pick, fefo_order, held_units, is_usable, select_batches

TODAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 9, tzinfo=UTC)


@st.composite
def stocks(draw: st.DrawFn) -> list[BatchStock]:
    return [
        BatchStock(
            i,
            draw(st.none() | st.integers(-5, 60).map(lambda d: TODAY + timedelta(days=d))),
            draw(st.integers(0, 40)),
            draw(st.booleans()),
        )
        for i in range(1, draw(st.integers(1, 6)) + 1)
    ]


@given(stocks(), st.integers(1, 120))
def test_a_suggestion_never_names_a_held_batch(stock: list[BatchStock], qty: int) -> None:
    held = {b.batch_id for b in stock if b.held}
    good = [b for b in stock if not b.held]
    assert not held & {b.batch_id for b in fefo_order(stock, TODAY)}
    usable = sum(b.on_hand for b in good if is_usable(b.expiry, TODAY))
    if qty <= usable:
        picks = select_batches(stock, qty, TODAY)
        assert not held & {p.batch_id for p in picks}
        # The same answer as if the held batches were not there at all.
        assert picks == select_batches(good, qty, TODAY)
        return
    with pytest.raises(DomainError) as exc:
        select_batches(stock, qty, TODAY)
    # Stock on hold is named as the cause only when it would have been enough.
    covered = qty <= usable + held_units(stock, TODAY)
    assert exc.value.code == ("BATCH_ON_HOLD" if covered else "STOCK_INSUFFICIENT")


@given(stocks(), st.data())
def test_choosing_a_held_batch_is_refused_whatever_the_reason(
    stock: list[BatchStock], data: st.DataObject
) -> None:
    chosen = data.draw(st.sampled_from(stock))
    why = Approval(1, NOW, "the box is open")
    try:
        picks = select_batches(stock, 1, TODAY, override=[Pick(chosen.batch_id, 1)], approval=why)
    except DomainError:
        return
    assert not chosen.held
    assert picks == (Pick(chosen.batch_id, 1),)


def test_the_next_good_batch_is_suggested_and_the_hold_named_when_it_matters() -> None:
    near = BatchStock(1, TODAY + timedelta(days=5), 10, held=True)
    far = BatchStock(2, TODAY + timedelta(days=50), 10)
    assert select_batches([near, far], 4, TODAY) == (Pick(2, 4),)
    with pytest.raises(DomainError) as exc:
        select_batches([near, far], 15, TODAY)
    assert exc.value.code == "BATCH_ON_HOLD"
    assert exc.value.details == {"needed": 15, "available": 10, "held": 10}
    with pytest.raises(DomainError) as exc:
        select_batches([near, far], 25, TODAY)
    assert exc.value.code == "STOCK_INSUFFICIENT"
    expired = BatchStock(3, TODAY - timedelta(days=1), 10, held=True)
    assert held_units([near, far, expired], TODAY) == 10


def test_release_takes_another_person_unless_the_center_says_otherwise() -> None:
    def release(actor: int, *, second: bool, reason: str = "supplier wrote back") -> Approval:
        return batch_hold.release_approval(
            placed_by=7, actor_id=actor, second_person=second, at=NOW, reason=reason
        )

    assert release(9, second=True).approver_id == 9
    with pytest.raises(DomainError) as exc:
        release(7, second=True)
    assert exc.value.code == "HOLD_RELEASE_SELF"
    assert release(7, second=False).approver_id == 7
    with pytest.raises(DomainError) as exc:
        release(7, second=False, reason=" ")
    assert exc.value.code == "REASON_REQUIRED"


def test_a_held_batch_moves_only_to_a_place_that_only_stores() -> None:
    batch_hold.check_transfer(held=False, only_stores=False, batch_id=1)
    batch_hold.check_transfer(held=True, only_stores=True, batch_id=1)
    with pytest.raises(DomainError) as exc:
        batch_hold.check_transfer(held=True, only_stores=False, batch_id=1)
    assert exc.value.code == "BATCH_ON_HOLD"
