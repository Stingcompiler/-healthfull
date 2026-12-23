"""Matching claimed transfers with deposits (ADR 0034): only what is certain is ``exact``."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain import bank_matching as bm
from domain.bank_matching import Claim, Coverage, Deposit, Grade

D = Decimal
DAY = date(2026, 12, 10)


def claim(
    id: str = "p1", ref: str = "FT123456", amount: Any = 15000, plus: int = 0, settled: bool = False
) -> Claim:
    return Claim(id, ref, D(amount), DAY + timedelta(days=plus), settled)


def deposit(
    id: int = 1, ref: str = "FT123456", amount: Any = 15000, plus: int = 0, text: str = ""
) -> Deposit:
    return Deposit(id, ref, text, D(amount), DAY + timedelta(days=plus))


def grade(
    claims: list[Claim], deposits: list[Deposit], id: str = "p1"
) -> tuple[Grade, tuple[int, ...]]:
    out = bm.match(claims, deposits).outcomes[id]
    return out.grade, out.deposits


def test_exact_needs_reference_amount_and_a_near_day() -> None:
    assert grade([claim()], [deposit()]) == (Grade.EXACT, (1,))
    assert grade([claim()], [deposit(plus=3)]) == (Grade.EXACT, (1,))
    assert grade([claim()], [deposit(plus=4)]) == (Grade.DATE_DIFFERS, (1,))
    assert grade([claim()], [deposit(amount=14999)]) == (Grade.AMOUNT_DIFFERS, (1,))


def test_without_the_reference_the_match_is_weak() -> None:
    for ref in ("", "FT999999"):
        assert grade([claim()], [deposit(ref=ref)]) == (Grade.WEAK, (1,))
        assert grade([claim()], [deposit(ref=ref, plus=2)]) == (Grade.NONE, ())
    assert grade([claim()], [deposit(ref=""), deposit(2, ref="")]) == (Grade.SEVERAL, (1, 2))
    assert grade([claim()], []) == (Grade.NONE, ())


def test_twins_and_rival_claims_are_a_persons_choice() -> None:
    assert grade([claim()], [deposit(), deposit(2)]) == (Grade.SEVERAL, (1, 2))
    rivals = [claim(), claim("p2")]
    assert grade(rivals, [deposit()]) == (Grade.SEVERAL, (1,))
    assert grade(rivals, [deposit()], "p2") == (Grade.SEVERAL, (1,))


def test_a_deposit_named_by_another_claim_is_not_offered_as_weak() -> None:
    both = [claim(), claim("p2", ref="FT777777")]
    assert grade(both, [deposit(ref="FT777777")]) == (Grade.NONE, ())
    assert grade(both, [deposit(ref="FT777777")], "p2") == (Grade.EXACT, (1,))


def test_settled_money_takes_its_deposit_first() -> None:
    """A second payment on a reference already confirmed by hand finds nothing."""
    done = claim("p0", settled=True)
    assert grade([done, claim()], [deposit()]) == (Grade.NONE, ())
    # Two such deposits did arrive: the second claim has one of its own.
    assert grade([done, claim()], [deposit(), deposit(2)]) == (Grade.EXACT, (2,))


def test_settled_claims_without_their_reference_each_need_a_deposit() -> None:
    done = [claim("a", ref="X11111", settled=True), claim("b", ref="X22222", settled=True)]
    result = bm.match(done, [deposit(ref="")])
    assert [result.outcomes[i].grade for i in ("a", "b")] == [Grade.WEAK, Grade.NONE]
    assert result.unclaimed == (1,)  # still nobody's by reference


def test_unclaimed_deposits_are_those_no_claim_names() -> None:
    result = bm.match(
        [claim(), claim("p2", ref="FT222222", amount=7)],
        [deposit(), deposit(2, ref="FT222222", amount=8), deposit(3, ref="Z9999", plus=1)],
    )
    assert result.unclaimed == (3,)


@pytest.mark.parametrize(
    ("ref", "text"),
    [
        ("FT123456", "TRF FT123456 FROM ALI"),
        ("FT123456", "trf ft-123 456 from ali"),
        ("123456", "حوالة رقم:١٢٣٤٥٦ من علي"),
        ("000123456", "Transfer 123456"),
        ("123456", "FT123456"),
    ],
)
def test_a_reference_inside_the_description(ref: str, text: str) -> None:
    assert grade([claim(ref=ref)], [deposit(ref="", text=text)]) == (Grade.EXACT, (1,))
    assert bm.names_reference(deposit(ref="", text=text), ref)


@pytest.mark.parametrize(
    ("ref", "text"),
    [
        ("123456", "Transfer 99123456"),
        ("123456", "Transfer 1234567"),
        ("10122026", "Transfer on 10/12/2026"),
        ("20261210", "Transfer on 2026-12-10"),
        ("150000", "Transfer of 1,500.00"),
        ("1500000", "Transfer of 15,000.00"),
        ("101530", "at 10:15:30"),
        ("12345", "Transfer 12345"),
        ("123", "123"),
    ],
)
def test_digits_that_only_look_like_the_reference(ref: str, text: str) -> None:
    assert not bm.names_reference(deposit(ref="", text=text), ref)


def test_one_reference_claimed_twice_is_never_exact() -> None:
    claims = [claim("p1", amount=500), claim("p2", amount=600)]
    result = bm.match(claims, [deposit(amount=500)])
    assert result.outcomes["p1"].grade is Grade.SEVERAL
    assert result.outcomes["p2"].grade is Grade.AMOUNT_DIFFERS


def test_leading_zeros_lost_by_excel_still_match() -> None:
    assert grade([claim(ref="000123")], [deposit(ref="123")]) == (Grade.EXACT, (1,))
    assert not bm.names_reference(deposit(ref="123"), "123")  # too short to prove anything


refs = st.sampled_from(["", "12", "R1111", "R2222", "01111", "1111"])
claims_ = st.lists(
    st.tuples(refs, st.sampled_from([5, 6]), st.integers(0, 6), st.booleans()), max_size=6
)
deposits_ = st.lists(st.tuples(refs, st.sampled_from([5, 6]), st.integers(0, 6)), max_size=6)


@given(claims_, deposits_, st.randoms(use_true_random=False))
def test_what_exact_promises(cs: list[Any], ds: list[Any], rnd: Any) -> None:
    claims = [claim(f"p{i}", r or "none", a, d, s) for i, (r, a, d, s) in enumerate(cs)]
    deposits = [deposit(i, r, a, d) for i, (r, a, d) in enumerate(ds)]
    result = bm.match(claims, deposits)
    by_id = {d.id: d for d in deposits}
    exact_deposits: list[int] = []
    assert set(result.outcomes) == {c.id for c in claims}
    for c in claims:
        out = result.outcomes[c.id]
        assert (out.grade is Grade.NONE) == (not out.deposits)
        if out.grade is Grade.EXACT and not c.settled:
            (only,) = out.deposits
            exact_deposits.append(only)
            assert by_id[only].amount == c.amount
            assert abs((by_id[only].on - c.on).days) <= bm.REFERENCE_DAYS
            assert bm.names_reference(by_id[only], c.reference_norm)
            # Nobody else may be offered it.
            others = [o for i, o in result.outcomes.items() if i != c.id]
            assert all(only not in o.deposits for o in others)
        if out.grade in (Grade.WEAK, Grade.DATE_DIFFERS, Grade.EXACT):
            assert all(by_id[i].amount == c.amount for i in out.deposits)
    assert len(exact_deposits) == len(set(exact_deposits))
    assert not set(result.unclaimed) & set(exact_deposits)
    rnd.shuffle(claims)
    rnd.shuffle(deposits)
    assert bm.match(claims, deposits) == result


def test_a_day_is_covered_only_when_it_had_ended() -> None:
    c = Coverage(
        (
            (date(2026, 12, 1), date(2026, 12, 10), date(2026, 12, 10)),
            (date(2026, 12, 12), date(2026, 12, 20), date(2026, 12, 23)),
        )
    )
    assert c.spans() == (
        (date(2026, 12, 1), date(2026, 12, 9)),
        (date(2026, 12, 12), date(2026, 12, 20)),
    )
    assert c.around(date(2026, 12, 9)) is not None
    assert c.around(date(2026, 12, 10)) is None  # loaded at noon: the evening is unknown
    assert c.around(date(2026, 12, 11)) is None
    assert c.is_edge(date(2026, 12, 19))
    assert not c.is_edge(date(2026, 12, 16))
    assert not c.is_edge(date(2026, 11, 1))
    joined = Coverage(
        (
            (date(2026, 12, 1), date(2026, 12, 9), date(2026, 12, 23)),
            (date(2026, 12, 10), date(2026, 12, 20), date(2026, 12, 23)),
        )
    )
    assert joined.spans() == ((date(2026, 12, 1), date(2026, 12, 20)),)
    assert Coverage(((DAY, DAY, DAY),)).spans() == ()
