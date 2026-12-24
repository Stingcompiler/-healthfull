"""Steps of a refund by cash or transfer, and its recipient (ADR 0038)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import DomainError
from domain.refund import (
    RefundMethod,
    RefundStatus,
    account_tail,
    require_known_payer,
    require_reversible,
    require_transition,
    same_person,
    validate_recipient,
)

S = RefundStatus
CASH, BANK = RefundMethod.CASH, RefundMethod.BANK_TRANSFER


def _allowed(method: RefundMethod, now: S, to: S) -> bool:
    try:
        require_transition(method, now, to)
    except DomainError:
        return False
    return True


def test_every_edge_of_both_methods() -> None:
    common = {(S.REQUESTED, S.APPROVED), (S.REQUESTED, S.REJECTED), (S.APPROVED, S.REJECTED)}
    edges = {m: {(a, b) for a in S for b in S if _allowed(m, a, b)} for m in (CASH, BANK)}
    assert edges[CASH] == common | {(S.APPROVED, S.PAID)}
    assert edges[BANK] == common | {
        (S.APPROVED, S.SENDING),
        (S.SENDING, S.APPROVED),
        (S.SENDING, S.PAID),
    }


@given(st.sampled_from([CASH, BANK]), st.lists(st.sampled_from(list(S)), max_size=12))
def test_money_leaves_at_most_once_and_only_after_approval(
    method: RefundMethod, wanted: list[S]
) -> None:
    now, path = S.REQUESTED, [S.REQUESTED]
    for to in wanted:
        if _allowed(method, now, to):
            now = to
            path.append(to)
    assert path.count(S.PAID) <= 1
    if S.PAID in path:
        assert path[-1] is S.PAID
        assert S.APPROVED in path
        assert (path[-2] is S.SENDING) == (method is BANK)


@pytest.mark.parametrize(
    ("method", "now", "to", "code"),
    [
        (CASH, S.PAID, S.PAID, "REFUND_NOT_APPROVED"),
        (CASH, S.APPROVED, S.APPROVED, "REFUND_NOT_REQUESTED"),
        (BANK, S.SENDING, S.REJECTED, "REFUND_BEING_SENT"),
        (BANK, S.SENDING, S.SENDING, "REFUND_BEING_SENT"),
        (BANK, S.APPROVED, S.PAID, "REFUND_NOT_SENDING"),
        (BANK, S.REQUESTED, S.SENDING, "REFUND_NOT_APPROVED"),
        (CASH, S.APPROVED, S.SENDING, "REFUND_NOT_APPROVED"),
        (CASH, S.PAID, S.REJECTED, "REFUND_NOT_REQUESTED"),
    ],
)
def test_a_refusal_says_why(method: RefundMethod, now: S, to: S, code: str) -> None:
    with pytest.raises(DomainError) as exc:
        require_transition(method, now, to)
    assert exc.value.code == code


def test_only_a_sent_transfer_comes_back_once() -> None:
    require_reversible(BANK, S.PAID, reversed_=False)
    for method, status, done, code in (
        (CASH, S.PAID, False, "REFUND_NOT_REVERSIBLE"),
        (BANK, S.SENDING, False, "REFUND_NOT_REVERSIBLE"),
        (BANK, S.PAID, True, "REFUND_REVERSED"),
    ):
        with pytest.raises(DomainError) as exc:
            require_reversible(method, status, reversed_=done)
        assert exc.value.code == code


def test_a_recipient_is_stored_in_one_form() -> None:
    r = validate_recipient("  عثمان   علي ", " بنكك ", " ٠٩١٢-٣٤٥ ٦٧٨ ")
    assert (r.name, r.bank_name, r.account) == ("عثمان علي", "بنكك", "0912345678")
    assert account_tail(r.account) == "5678"


@pytest.mark.parametrize(
    ("name", "bank", "account", "field"),
    [
        (" ", "Bankak", "123456", "name"),
        ("Osman Ali", "", "123456", "bank_name"),
        ("Osman Ali", "Bankak", "12-3", "account"),
        ("Osman Ali", "Bankak", "no digits", "account"),
        ("Osman Ali", "Bankak", "9" * 41, "account"),
    ],
)
def test_a_wrong_recipient_names_the_field_and_not_the_value(
    name: str, bank: str, account: str, field: str
) -> None:
    with pytest.raises(DomainError) as exc:
        validate_recipient(name, bank, account)
    assert exc.value.code == "REFUND_RECIPIENT_INVALID"
    assert exc.value.details == {"field": field}


@given(st.text(alphabet="0123456789AB", min_size=4, max_size=40))
def test_the_tail_never_shows_the_whole_account(account: str) -> None:
    tail = account_tail(account)
    assert account.endswith(tail)
    assert 0 < len(tail) <= len(account) / 2


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("osman ali", "osman ali", True),
        ("osman ali", "osman mohamed ali hassan", True),
        ("osman mohamed ali hassan", "osman hassan", True),
        ("ali osman", "osman ali", False),
        ("osman", "osman ali", False),  # one name alone says too little
        ("osman", "osman", True),
        ("osman ali", "osman hassan", False),
        ("osman osman", "osman ali", False),
        ("", "", False),
    ],
)
def test_names_that_can_be_one_person(one: str, other: str, same: bool) -> None:
    assert same_person(one, other) is same
    assert same_person(other, one) is same


def test_the_sender_counts_before_the_patient() -> None:
    def differs(to: str, senders: list[str], why: str = "") -> bool:
        return require_known_payer(
            to, senders=senders, patient=["sara omer", "ساره عمر"], explanation=why
        )

    assert differs("ساره عمر", []) is False
    assert differs("osman ali", ["osman ali"]) is False  # the father paid, the father gets it
    assert differs("sara omer", ["", "osman ali"], "the patient herself") is True
    for senders, compared in ((["osman ali"], "sender"), ([], "patient"), ([""], "patient")):
        with pytest.raises(DomainError) as exc:
            differs("huda salih", senders)
        assert exc.value.code == "REFUND_RECIPIENT_DIFFERS"
        assert exc.value.details == {"compared_with": compared}
