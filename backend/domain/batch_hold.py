"""Holding a suspect batch and releasing it (ADR 0037).

A hold stops a batch leaving to a patient or to a place that gives stock out. Anyone who may
hold may do it alone and at once: a wrong hold costs a delay, a missing one can harm. Giving
the batch back is the risky step, so it takes a reason and, unless the center switched that
off, another person than the one who held it.

Error codes: ``HOLD_RELEASE_SELF``, ``REASON_REQUIRED``, ``BATCH_ON_HOLD``.
"""

from __future__ import annotations

from datetime import datetime

from domain.audit import Approval
from domain.errors import DomainError

__all__ = ["check_transfer", "release_approval"]


def release_approval(
    *,
    placed_by: int,
    actor_id: int,
    second_person: bool,
    at: datetime,
    reason: str = "",
    reason_code: str | None = None,
) -> Approval:
    """Who releases a hold, when and why.

    Raises:
        DomainError: ``HOLD_RELEASE_SELF`` when whoever placed it releases it and the center asks
            for a second person; the errors of :class:`Approval`.
    """
    if second_person and actor_id == placed_by:
        raise DomainError("HOLD_RELEASE_SELF", "Another person must release this hold")
    return Approval(actor_id, at, reason, reason_code)


def check_transfer(*, held: bool, only_stores: bool, batch_id: int) -> None:
    """A held batch moves only to a place that only stores (quarantine, or a main store that
    does not dispense), where nobody is given any. The hold goes with it.

    Raises:
        DomainError: ``BATCH_ON_HOLD``.
    """
    if held and not only_stores:
        raise DomainError(
            "BATCH_ON_HOLD", "The batch is on hold and stays where it is", batch_id=batch_id
        )
