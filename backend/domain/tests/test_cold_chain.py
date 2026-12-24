"""The temperature log: limits, late readings and gaps (ADR 0037)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain import cold_chain as cc
from domain.errors import DomainError

D = Decimal
NOW = datetime(2026, 12, 24, 9, tzinfo=UTC)
FRIDGE = cc.Limits(D("2.0"), D("8.0"))


def code_of(call) -> str:
    with pytest.raises(DomainError) as exc:
        call()
    return exc.value.code


def test_the_limits_themselves_are_inside() -> None:
    assert FRIDGE.breach(D("2.0")) is None
    assert FRIDGE.breach(D("8.0")) is None
    assert FRIDGE.breach(D("1.9")) is cc.Breach.BELOW
    assert FRIDGE.breach(D("8.1")) is cc.Breach.ABOVE
    for low, high in (("8.0", "2.0"), ("5.0", "5.0")):
        assert code_of(lambda a=low, b=high: cc.Limits(D(a), D(b))) == "TEMPERATURE_LIMITS_INVALID"


@pytest.mark.parametrize("bad", [D("70.1"), D("-90.1"), D("5.15"), D("NaN"), D("Infinity"), 5.0])
def test_a_typing_slip_is_not_a_temperature(bad) -> None:
    assert code_of(lambda: cc.temperature(bad)) == "TEMPERATURE_INVALID"


def test_when_a_reading_may_have_been_taken() -> None:
    assert cc.check_read_at(NOW, NOW) == NOW
    assert cc.check_read_at(NOW - timedelta(days=31), NOW)
    assert code_of(lambda: cc.check_read_at(NOW + timedelta(seconds=1), NOW)) == "READING_IN_FUTURE"
    assert code_of(lambda: cc.check_read_at(NOW - timedelta(days=32), NOW)) == "READING_TOO_OLD"
    assert code_of(lambda: cc.check_read_at(NOW.replace(tzinfo=None), NOW)) == "INVALID_TIMESTAMP"


def test_a_reading_written_down_afterwards_is_late() -> None:
    assert not cc.is_late(NOW - timedelta(minutes=30), NOW)
    assert cc.is_late(NOW - timedelta(minutes=31), NOW)


def test_how_often_a_place_is_read() -> None:
    assert cc.check_interval(None) is None
    assert cc.check_interval(12) == 12
    for bad in (0, -1, 169, True):
        assert code_of(lambda b=bad: cc.check_interval(b)) == "CHECK_INTERVAL_INVALID"


def test_gaps_of_a_fridge_read_twice_a_day() -> None:
    def at(hours: float) -> datetime:
        return NOW + timedelta(hours=hours)

    # Read at 0, 12, 26 (two hours late: no gap), then the power fails until hour 50.
    taken = [at(0), at(12), at(26), at(50)]
    assert cc.log_gaps(taken, 12, at(0), at(51)) == [cc.Gap(at(26), at(50))]
    # Nobody has been back yet: the gap is still open.
    assert cc.log_gaps(taken[:3], 12, at(0), at(48)) == [cc.Gap(at(26), at(48), open=True)]
    # Never read since it was set up.
    assert cc.log_gaps([], 12, at(0), at(16)) == [cc.Gap(at(0), at(16), open=True)]
    # Nothing is expected of a place without an interval.
    assert cc.log_gaps([], None, at(0), at(900)) == []


@given(
    st.lists(st.integers(0, 400), max_size=25),
    st.integers(1, 48),
    st.integers(0, 400),
)
def test_gaps_are_exactly_the_waits_that_were_too_long(
    offsets: list[int], every: int, until: int
) -> None:
    since, end = NOW, NOW + timedelta(hours=until)
    taken = [NOW + timedelta(hours=h) for h in offsets]
    gaps = cc.log_gaps(taken, every, since, end)
    allowed = timedelta(hours=every) * 5 / 4
    seen = sorted({since, *(t for t in taken if since <= t <= end)})
    for gap in gaps:
        assert gap.end - gap.start > allowed
        assert not any(gap.start < t < gap.end for t in seen)
        assert gap.open == (gap.start == seen[-1])
    assert all(a.end <= b.start for a, b in pairwise(gaps))
    # Every moment outside a gap has a reading at most ``allowed`` before it.
    covered = [g.start for g in gaps]
    for a, b in zip(seen, [*seen[1:], end], strict=True):
        assert (b - a > allowed) == (a in covered)
