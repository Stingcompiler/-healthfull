from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from domain.errors import DomainError
from domain.money import HUNDRED, q
from domain.pricing import (
    PriceVersion,
    RoundingRule,
    RoundMode,
    bulk_percentage_update,
    day_start,
    effective_version,
    round_price,
    start_now,
    start_on,
    unit_price,
)

D0 = date(2026, 1, 1)
prices = st.decimals(min_value=0, max_value=Decimal("10000000"), places=2)
steps = st.sampled_from([Decimal(s) for s in ("0.01", "0.05", "0.50", "1", "5", "10", "50", "100")])
modes = st.sampled_from(list(RoundMode))
percents = st.decimals(min_value=Decimal("-99.99"), max_value=Decimal("500"), places=2)


KHARTOUM = ZoneInfo("Africa/Khartoum")


def moment(day: date, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KHARTOUM)


T0 = moment(D0)


@st.composite
def version_lists(draw: st.DrawFn) -> list[PriceVersion]:
    """Versions starting at any minute, several of them possibly on one day."""
    offsets = draw(st.lists(st.integers(0, 30 * 1440), min_size=1, max_size=8, unique=True))
    return [
        PriceVersion(
            version_id=i + 1,
            starts_at=T0 + timedelta(minutes=o),
            prices={"CONS": Decimal(1000 + o)},
        )
        for i, o in enumerate(offsets)
    ]


# --- effective version (invariant 6) ---------------------------------------------------


@given(version_lists(), st.integers(-10, 31 * 1440))
def test_effective_version_is_latest_started_at_or_before_the_moment(
    versions: list[PriceVersion], offset: int
) -> None:
    at = T0 + timedelta(minutes=offset)
    started = [v for v in versions if v.starts_at <= at]
    if not started:
        with pytest.raises(DomainError) as exc:
            effective_version(versions, at)
        assert exc.value.code == "NO_EFFECTIVE_PRICE_LIST"
        return
    chosen = effective_version(versions, at)
    assert chosen.starts_at == max(v.starts_at for v in started)
    assert chosen.starts_at <= at
    # Order of the input never matters.
    assert effective_version(list(reversed(versions)), at) == chosen
    assert unit_price(versions, "CONS", at) == chosen.prices["CONS"]


def test_version_takes_effect_at_its_first_moment() -> None:
    v1 = PriceVersion(1, moment(date(2026, 1, 1)), {"X": Decimal("100.00")})
    v2 = PriceVersion(2, moment(date(2026, 3, 1)), {"X": Decimal("120.00")})
    v3 = PriceVersion(3, moment(date(2026, 3, 1), 14, 5), {"X": Decimal("150.00")})
    versions = [v1, v2, v3]
    assert unit_price(versions, "X", moment(date(2026, 2, 28), 23, 59)) == Decimal("100.00")
    assert unit_price(versions, "X", moment(date(2026, 3, 1))) == Decimal("120.00")
    assert unit_price(versions, "X", moment(date(2026, 3, 1), 14, 4)) == Decimal("120.00")
    assert unit_price(versions, "X", moment(date(2026, 3, 1), 14, 5)) == Decimal("150.00")


def test_a_day_begins_at_midnight_in_khartoum() -> None:
    assert day_start(date(2026, 10, 7), KHARTOUM) == datetime(2026, 10, 6, 22, tzinfo=UTC)
    # Before November 2017 Khartoum was at UTC+3; an old version keeps its own day.
    assert day_start(date(2017, 1, 1), KHARTOUM) == datetime(2016, 12, 31, 21, tzinfo=UTC)


@given(st.dates(date(2016, 1, 1), date(2035, 12, 31)))
def test_a_dated_version_covers_exactly_the_days_from_its_date(day: date) -> None:
    """A date that becomes a moment means the same: every moment of the day and after it, no
    moment before it."""
    start = day_start(day, KHARTOUM)
    assert start.astimezone(KHARTOUM).date() == day
    assert (start - timedelta(microseconds=1)).astimezone(KHARTOUM).date() < day


def test_dates_and_naive_datetimes_are_refused() -> None:
    v1 = PriceVersion(1, T0, {"X": Decimal("1.00")})
    for wrong in (D0, datetime(2026, 1, 2)):
        with pytest.raises(TypeError):
            effective_version([v1], wrong)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            PriceVersion(2, wrong, {})  # type: ignore[arg-type]


def test_unknown_item_has_no_price() -> None:
    v1 = PriceVersion(1, T0, {"X": Decimal("1.00")})
    with pytest.raises(DomainError) as exc:
        unit_price([v1], "Y", T0)
    assert exc.value.code == "PRICE_NOT_FOUND"


def test_versions_reject_bad_prices() -> None:
    with pytest.raises(DomainError) as exc:
        PriceVersion(1, T0, {"X": Decimal("-1.00")})
    assert exc.value.code == "INVALID_PRICE"
    with pytest.raises(DomainError):
        PriceVersion(1, T0, {"X": Decimal("1.005")})


# --- the start of a new version ---------------------------------------------------------


def test_new_version_date_rules() -> None:
    v1 = PriceVersion(1, moment(date(2026, 10, 1)), {})
    today = date(2026, 10, 7)
    now = moment(today, 11, 20)

    def on(day: date, existing: list[PriceVersion]) -> datetime:
        return start_on(existing, day, now, KHARTOUM)

    assert on(date(2026, 10, 8), [v1]) == moment(date(2026, 10, 8))
    assert on(date(2026, 11, 1), [v1]) == moment(date(2026, 11, 1))
    # Only a list with nothing effective yet may be dated today (no invoice priced from it).
    assert on(today, []) == moment(today)
    assert on(today, [PriceVersion(3, moment(date(2026, 12, 1)), {})]) == moment(today)
    with pytest.raises(DomainError) as exc:
        on(date(2026, 10, 6), [v1])
    assert exc.value.code == "PRICE_VERSION_BACKDATED"
    # Dating a second version today would start it this morning, before invoices already
    # approved today (invariant 6).
    with pytest.raises(DomainError) as exc:
        on(today, [v1])
    assert exc.value.code == "PRICE_VERSION_BACKDATED"
    v2 = PriceVersion(2, moment(date(2026, 11, 1)), {})
    with pytest.raises(DomainError) as exc:
        on(date(2026, 11, 1), [v1, v2])
    assert exc.value.code == "PRICE_VERSION_DATE_TAKEN"


def test_today_is_the_day_in_khartoum_not_in_utc() -> None:
    v1 = PriceVersion(1, moment(date(2026, 10, 1)), {})
    just_after_midnight = moment(date(2026, 10, 8), 0, 30)  # still 7 October in UTC
    with pytest.raises(DomainError) as exc:
        start_on([v1], date(2026, 10, 8), just_after_midnight, KHARTOUM)
    assert exc.value.code == "PRICE_VERSION_BACKDATED"


def test_a_version_starting_today_needs_prices() -> None:
    """It is effective (and read-only) at once: an empty one leaves the list unpriced."""
    today = date(2026, 10, 7)
    now = moment(today, 9)
    with pytest.raises(DomainError) as exc:
        start_on([], today, now, KHARTOUM, priced=False)
    assert exc.value.code == "PRICE_VERSION_EMPTY"
    # A future version may start empty: it is edited until it starts.
    start_on([], date(2026, 10, 8), now, KHARTOUM, priced=False)
    start_on([], today, now, KHARTOUM, priced=True)
    with pytest.raises(DomainError) as exc:
        start_now([], now, KHARTOUM, reason="dollar", priced=False)
    assert exc.value.code == "PRICE_VERSION_EMPTY"


def test_a_version_starting_now_needs_a_reason_and_its_own_moment() -> None:
    now = moment(date(2026, 10, 7), 11, 20)
    v1 = PriceVersion(1, moment(date(2026, 10, 7)), {})
    assert start_now([v1], now, KHARTOUM, reason="the dollar rose 25%") == now
    for blank in ("", "   "):
        with pytest.raises(DomainError) as exc:
            start_now([v1], now, KHARTOUM, reason=blank)
        assert exc.value.code == "REASON_REQUIRED"
    with pytest.raises(DomainError) as exc:
        start_now([v1, PriceVersion(2, now, {})], now, KHARTOUM, reason="x")
    assert exc.value.code == "PRICE_VERSION_DATE_TAKEN"


@given(version_lists(), st.integers(0, 31 * 1440), st.integers(1, 5000), st.integers(0, 40))
def test_a_new_version_never_changes_an_earlier_approval(
    versions: list[PriceVersion], now_offset: int, before: int, day_ahead: int
) -> None:
    """Invariant 6: whatever start the rules allow, every moment up to now keeps its
    version, and from its start the new version (or a later one) prices."""
    now = T0 + timedelta(minutes=now_offset)
    approved_at = now - timedelta(minutes=before)
    day = now.astimezone(KHARTOUM).date() + timedelta(days=day_ahead)
    wanted = now if day_ahead == 0 else day_start(day, KHARTOUM)
    assume(all(v.starts_at != wanted for v in versions))  # PRICE_VERSION_DATE_TAKEN
    start = (
        start_now(versions, now, KHARTOUM, reason="x")
        if day_ahead == 0
        else start_on(versions, day, now, KHARTOUM)
    )
    new = PriceVersion(99, start, {"CONS": Decimal("1.00")})
    assert start >= now
    if any(v.starts_at <= approved_at for v in versions):
        assert effective_version([*versions, new], approved_at) == effective_version(
            versions, approved_at
        )
    assert effective_version([*versions, new], start) == new


# --- rounding -------------------------------------------------------------------------


@given(prices, steps, modes)
def test_round_price_lands_on_a_step_near_the_amount(
    x: Decimal, step: Decimal, mode: RoundMode
) -> None:
    r = round_price(x, RoundingRule(step, mode))
    assert r % step == 0
    assert r >= 0
    assert r == q(r)
    if mode is RoundMode.UP:
        assert x <= r < x + step
    elif mode is RoundMode.DOWN:
        assert x - step < r <= x
    else:
        assert abs(r - x) <= step / 2


@given(prices, prices, steps, modes)
def test_round_price_is_monotonic(a: Decimal, b: Decimal, step: Decimal, mode: RoundMode) -> None:
    lo, hi = sorted((a, b))
    rule = RoundingRule(step, mode)
    assert round_price(lo, rule) <= round_price(hi, rule)


def test_round_price_known_values() -> None:
    assert round_price(Decimal("1234.50"), RoundingRule(Decimal(5))) == Decimal("1235.00")
    assert round_price(Decimal("1232.49"), RoundingRule(Decimal(5))) == Decimal("1230.00")
    assert round_price(Decimal("1232.50"), RoundingRule(Decimal(5))) == Decimal("1235.00")
    assert round_price(Decimal("1201.00"), RoundingRule(Decimal(100), RoundMode.UP)) == Decimal(
        "1300.00"
    )
    assert round_price(Decimal("1299.99"), RoundingRule(Decimal(100), RoundMode.DOWN)) == Decimal(
        "1200.00"
    )


@pytest.mark.parametrize("bad", [Decimal(0), Decimal("-1"), Decimal("0.001")])
def test_rounding_step_must_be_positive_money(bad: Decimal) -> None:
    with pytest.raises(DomainError) as exc:
        RoundingRule(bad)
    assert exc.value.code == "INVALID_ROUNDING_STEP"


# --- bulk percentage update -----------------------------------------------------------


@given(
    st.dictionaries(st.text(min_size=1, max_size=4), prices, max_size=20), percents, steps, modes
)
def test_bulk_update_scales_every_price_and_rounds(
    table: dict[str, Decimal], percent: Decimal, step: Decimal, mode: RoundMode
) -> None:
    rule = RoundingRule(step, mode)
    out = bulk_percentage_update(table, percent, rule)
    assert set(out) == set(table)
    for key, old in table.items():
        assert out[key] == round_price(old * (HUNDRED + percent) / HUNDRED, rule)
        assert out[key] >= 0
        if percent >= 0:
            assert out[key] >= round_price(old, rule)
        else:
            assert out[key] <= round_price(old, rule)


@given(st.dictionaries(st.integers(1, 50), prices, min_size=1, max_size=20), percents)
def test_bulk_update_can_target_a_subset(table: dict[int, Decimal], percent: Decimal) -> None:
    only = set(list(table)[: len(table) // 2])
    out = bulk_percentage_update(table, percent, RoundingRule(), only=only)
    for key, old in table.items():
        if key not in only:
            assert out[key] == old


def test_bulk_update_example() -> None:
    out = bulk_percentage_update(
        {"A": Decimal("1000.00"), "B": Decimal("2499.00")},
        Decimal(15),
        RoundingRule(Decimal(50), RoundMode.HALF_UP),
    )
    assert out == {"A": Decimal("1150.00"), "B": Decimal("2850.00")}


@pytest.mark.parametrize("bad", [Decimal(-100), Decimal(-150), Decimal(1001)])
def test_bulk_update_refuses_absurd_percentages(bad: Decimal) -> None:
    with pytest.raises(DomainError) as exc:
        bulk_percentage_update({"A": Decimal("1.00")}, bad)
    assert exc.value.code == "INVALID_PERCENT"


@given(st.integers(1, 3000))
def test_bulk_update_unknown_subset_key_is_refused(n: int) -> None:
    assume(n != 1)
    with pytest.raises(DomainError) as exc:
        bulk_percentage_update({1: Decimal("1.00")}, 10, only={n})
    assert exc.value.code == "PRICE_NOT_FOUND"
