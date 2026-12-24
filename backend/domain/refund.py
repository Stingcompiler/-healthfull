"""Refund by cash or by bank transfer: its steps and who receives it (FEATURES 6.7, ADR 0038).

* Cash: ``requested`` -> ``approved`` -> ``paid`` (from the paying cashier's open drawer).
* Bank transfer: ``requested`` -> ``approved`` -> ``sending`` -> ``paid``. ``sending`` means one
  person took it to the bank's app: nobody else may send it, refuse it or pay it another way,
  and its amount is held back from the patient's credit. It ends with the bank's reference
  (``paid``), or goes back to ``approved`` with a reason when nothing was sent.
* ``rejected`` and ``paid`` are final. A transfer the bank returned is reversed by a linked
  record today, once; cash is never reversed.

The recipient of a transfer is named in the request, so the approver approves the account too.
:func:`same_person` decides whether it is somebody other than who paid: a warning a person
answers with a reason, never a refusal.

Error codes: ``REFUND_NOT_REQUESTED``, ``REFUND_NOT_APPROVED``, ``REFUND_NOT_SENDING``,
``REFUND_BEING_SENT``, ``REFUND_METHOD_DIFFERS``, ``REFUND_NOT_REVERSIBLE``,
``REFUND_REVERSED``, ``REFUND_RECIPIENT_INVALID``, ``REFUND_RECIPIENT_DIFFERS``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from domain.errors import DomainError
from domain.payments import normalize_reference

__all__ = [
    "Recipient",
    "RefundMethod",
    "RefundStatus",
    "account_tail",
    "require_known_payer",
    "require_reversible",
    "require_transition",
    "same_person",
    "validate_recipient",
]


class RefundMethod(StrEnum):
    CASH = "cash"
    BANK_TRANSFER = "bank_transfer"


class RefundStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    SENDING = "sending"
    REJECTED = "rejected"
    PAID = "paid"


_S = RefundStatus
_COMMON = {
    (_S.REQUESTED, _S.APPROVED),
    (_S.REQUESTED, _S.REJECTED),
    (_S.APPROVED, _S.REJECTED),
}
_EDGES = {
    RefundMethod.CASH: frozenset(_COMMON | {(_S.APPROVED, _S.PAID)}),
    RefundMethod.BANK_TRANSFER: frozenset(
        _COMMON | {(_S.APPROVED, _S.SENDING), (_S.SENDING, _S.APPROVED), (_S.SENDING, _S.PAID)}
    ),
}
_REFUSALS = {
    _S.APPROVED: ("REFUND_NOT_REQUESTED", "The refund is not awaiting approval"),
    _S.REJECTED: ("REFUND_NOT_REQUESTED", "The refund is already decided"),
    _S.SENDING: ("REFUND_NOT_APPROVED", "Only an approved refund can be sent"),
    _S.PAID: ("REFUND_NOT_APPROVED", "Only an approved refund can be paid"),
}


def require_transition(method: RefundMethod, now: RefundStatus, to: RefundStatus) -> None:
    """Raises a refusal naming why a refund paid by ``method`` cannot go from ``now`` to ``to``."""
    if (now, to) in _EDGES[method]:
        return
    if now is _S.SENDING:
        raise DomainError("REFUND_BEING_SENT", "Somebody is sending this refund by bank transfer")
    if method is RefundMethod.BANK_TRANSFER and to is _S.PAID:
        raise DomainError("REFUND_NOT_SENDING", "Nobody is sending this refund")
    code, message = _REFUSALS.get(to, ("REFUND_NOT_REQUESTED", "The refund cannot change so"))
    raise DomainError(code, message, status=str(now))


def require_reversible(method: RefundMethod, status: RefundStatus, *, reversed_: bool) -> None:
    """Only a transfer that was sent can come back, once."""
    if method is not RefundMethod.BANK_TRANSFER or status is not _S.PAID:
        raise DomainError("REFUND_NOT_REVERSIBLE", "Only a transfer that was sent can come back")
    if reversed_:
        raise DomainError("REFUND_REVERSED", "This transfer was already recorded as returned")


@dataclass(frozen=True, slots=True)
class Recipient:
    """Whose account a refund goes to. Personal data: never in a message, a log or an error."""

    name: str
    bank_name: str
    account: str


def validate_recipient(name: str, bank_name: str, account: str) -> Recipient:
    """The recipient as stored: trimmed, digits in one script. The account is a bank account
    number or the phone number of a wallet.

    Raises:
        DomainError: ``REFUND_RECIPIENT_INVALID`` with the ``field``, never its value.
    """
    values = {
        "name": " ".join(name.split()),
        "bank_name": " ".join(bank_name.split()),
        "account": normalize_reference(account),
    }
    limits = {"name": (2, 200), "bank_name": (2, 100), "account": (4, 40)}
    for field, value in values.items():
        low, high = limits[field]
        if not low <= len(value) <= high:
            raise DomainError(
                "REFUND_RECIPIENT_INVALID", "Check the recipient's details", field=field
            )
    if not any(ch.isdigit() for ch in values["account"]):
        raise DomainError(
            "REFUND_RECIPIENT_INVALID", "Check the recipient's details", field="account"
        )
    return Recipient(**values)


def account_tail(account: str) -> str:
    """The last four characters, enough to recognise an account and not to use it. A short
    account shows half of itself at most."""
    return account[-min(4, len(account) // 2) :]


def same_person(one: str, other: str) -> bool:
    """Whether two folded names (``hs_normalize_text``) can be one person: equal, or the
    shorter one has two names or more and the longer one contains them in the same order.
    Bank apps cut names, and files often hold four."""
    a, b = sorted((one.split(), other.split()), key=len)
    if a == b:
        return bool(a)
    if len(a) < 2:
        return False
    rest = iter(b)
    return all(part in rest for part in a)


def require_known_payer(
    recipient: str, *, senders: Iterable[str], patient: Iterable[str], explanation: str
) -> bool:
    """True when the money goes to somebody other than who paid.

    Who paid is the sender of the transfers behind the credit when one is recorded, else the
    patient. All names are folded. Somebody else needs ``explanation``.

    Raises:
        DomainError: ``REFUND_RECIPIENT_DIFFERS`` without one, saying only which name it was
            compared with.
    """
    known = [s for s in senders if s]
    names = known or [p for p in patient if p]
    if any(same_person(recipient, name) for name in names):
        return False
    if not explanation.strip():
        raise DomainError(
            "REFUND_RECIPIENT_DIFFERS",
            "The account is not in the name of whoever paid; say whose it is and why",
            compared_with="sender" if known else "patient",
        )
    return True
