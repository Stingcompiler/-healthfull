"""Batches on hold: placing, releasing and what a hold covers (FEATURES 8.17, ADR 0037).

A hold covers a batch in one store, or everywhere. While it lasts the batch is owned and
counted but not given: ``services`` leaves it out of the suggestion and refuses a dispense, and
a transfer to any store that gives something out (``Store.only_stores``), with
``BATCH_ON_HOLD``; a trigger on ``StockMove`` refuses the same moves whatever writes them.

Locks: whoever moves stock locks its balances, then its batches (:func:`lock_batches`, in id
order), and only then asks what is held. Placing or releasing a hold locks the batch. So a
hold and a dispense of the same batch take turns: a dispense that waited for the hold sees it
and is refused; a hold that waited for the dispense is placed after it, and the patient is on
the hold's list.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import pghistory
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet, Sum
from django.utils import timezone

from apps.core.models import Policy, ReasonCode, User
from apps.core.services import notify_kind, require_permission, resolve_reason
from apps.pharmacy.models import (
    Batch,
    BatchHold,
    BatchHoldRelease,
    StockBalance,
    Store,
    TemperatureReview,
)
from domain import batch_hold as rules
from domain.errors import DomainError

__all__ = [
    "HeldStock",
    "active_holds",
    "carry_holds",
    "held_balances",
    "held_stock",
    "held_units",
    "lock_batches",
    "place_hold",
    "place_on",
    "release_hold",
]


# --- what is held -----------------------------------------------------------------------------


def active_holds() -> QuerySet[BatchHold]:
    return BatchHold.objects.filter(release__isnull=True)


@dataclass(frozen=True, slots=True)
class HeldStock:
    """The unreleased holds of some batches, oldest first."""

    by_batch: dict[int, list[BatchHold]] = field(default_factory=dict)

    def covering(self, batch_id: int, store_id: int) -> BatchHold | None:
        """The first hold that keeps ``batch_id`` in ``store_id``, if any."""
        return next(
            (h for h in self.by_batch.get(batch_id, ()) if h.store_id in (None, store_id)), None
        )

    def covers(self, batch_id: int, store_id: int) -> bool:
        return self.covering(batch_id, store_id) is not None


def held_stock(batch_ids: Iterable[int]) -> HeldStock:
    by_batch: dict[int, list[BatchHold]] = defaultdict(list)
    for hold in (
        active_holds()
        .filter(batch_id__in=set(batch_ids))
        .select_related("reason_code", "placed_by")
        .order_by("placed_at", "id")
    ):
        by_batch[hold.batch_id].append(hold)
    return HeldStock(dict(by_batch))


def held_balances() -> QuerySet[StockBalance]:
    """Stock on hand that is on hold."""
    return StockBalance.objects.filter(
        Exists(
            active_holds().filter(
                Q(store__isnull=True) | Q(store=OuterRef("store_id")), batch=OuterRef("batch_id")
            )
        ),
        qty_base__gt=0,
    )


def held_units(
    *, store: Store | None = None, items: Collection[int] | None = None
) -> dict[int, int]:
    """Units on hold per item (one store or all); items without any are not in it."""
    qs = held_balances()
    if store is not None:
        qs = qs.filter(store=store)
    if items is not None:
        qs = qs.filter(item_id__in=items)
    return {
        row["item_id"]: int(row["units"])
        for row in qs.order_by().values("item_id").annotate(units=Sum("qty_base"))
    }


def lock_batches(batch_ids: Iterable[int]) -> None:
    """Take turns with holds of these batches. Call it after locking the balances."""
    list(
        Batch.objects.select_for_update(no_key=True)
        .filter(pk__in=set(batch_ids))
        .order_by("id")
        .values_list("pk", flat=True)
    )


# --- placing ----------------------------------------------------------------------------------


def place_hold(
    *,
    batch: Batch,
    store: Store | None,
    actor: User,
    reason_code: str | None,
    note: str = "",
) -> BatchHold:
    """Put a batch on hold in ``store``, or everywhere without one. One person is enough.

    The batch may have no stock left: a recall that comes after the last box was given still
    needs its patients, and a later delivery of the same batch must not be given either.

    Raises:
        PermissionDenied: without ``pharmacy.hold_batch``.
        DomainError: ``BATCH_ALREADY_HELD`` (the same hold, for the same reason, is still
            on), reason errors.
    """
    require_permission(actor, "pharmacy.hold_batch")
    reason = resolve_reason(reason_code, "batch_hold", note)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="hold batch"):
        lock_batches([batch.pk])
        (hold,) = place_on([batch.pk], store=store, actor=actor, reason=reason, note=note)
        tell_held([hold])
    return hold


def tell_held(placed: Sequence[BatchHold]) -> None:
    """Tell everyone who dispenses which batches must not be given any more."""
    named = Batch.objects.select_related("item").filter(pk__in=[h.batch_id for h in placed])
    notify_kind(
        "batch_held",
        hold_id=placed[0].pk,
        count=len(placed),
        # The first few by name: the list of holds has them all.
        batches=[
            f"{b.item.brand_name or b.item.generic_name} ({b.batch_no})"
            for b in named.order_by("id")[:3]
        ],
    )


def place_on(
    batch_ids: Sequence[int],
    *,
    store: Store | None,
    actor: User,
    reason: ReasonCode,
    note: str,
    review: TemperatureReview | None = None,
) -> list[BatchHold]:
    """Write the holds of batches the caller locked (:func:`lock_batches`)."""
    again = active_holds().filter(
        batch_id__in=batch_ids, store=store, reason_code=reason, follows__isnull=True
    )
    if (same := again.first()) is not None:
        raise DomainError(
            "BATCH_ALREADY_HELD",
            "The batch is already on hold there for this reason",
            hold_id=same.pk,
            batch_id=same.batch_id,
        )
    now = timezone.now()
    return [
        BatchHold.objects.create(
            batch_id=batch_id,
            store=store,
            reason_code=reason,
            note=note.strip()[:500],
            placed_by=actor,
            placed_at=now,
            review=review,
        )
        for batch_id in sorted(batch_ids)
    ]


def carry_holds(
    batch_ids: Collection[int], *, from_store_id: int, to_store_id: int, at: datetime
) -> list[BatchHold]:
    """The holds of ``from_store`` on units arriving in ``to_store`` go with them.

    Also a hold placed while they were on the way. Each keeps its reason and the person who
    placed it. The caller locked the batches.
    """
    holds = list(
        active_holds()
        .filter(batch_id__in=batch_ids, store_id__in=(from_store_id, to_store_id))
        .order_by("id")
    )
    there = {h.follows_id or h.pk for h in holds if h.store_id == to_store_id}
    out = []
    for hold in holds:
        first = hold.follows_id or hold.pk
        if hold.store_id != from_store_id or first in there:
            continue
        there.add(first)
        out.append(
            BatchHold.objects.create(
                batch_id=hold.batch_id,
                store_id=to_store_id,
                reason_code_id=hold.reason_code_id,
                note=hold.note,
                placed_by_id=hold.placed_by_id,
                placed_at=at,
                follows_id=first,
            )
        )
    return out


# --- releasing --------------------------------------------------------------------------------


def release_hold(
    hold: BatchHold, *, actor: User, reason_code: str | None, note: str = ""
) -> BatchHoldRelease:
    """End one hold. The batch is given again once no other hold covers it.

    Raises:
        PermissionDenied: without ``pharmacy.release_hold``.
        DomainError: ``HOLD_ALREADY_RELEASED``, ``HOLD_RELEASE_SELF`` (whoever placed it,
            unless ``Policy.hold_release_second_person`` is off), reason errors.
    """
    require_permission(actor, "pharmacy.release_hold")
    reason = resolve_reason(reason_code, "batch_release", note)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="release batch"):
        lock_batches([hold.batch_id])
        if BatchHoldRelease.objects.filter(hold=hold).exists():
            raise DomainError("HOLD_ALREADY_RELEASED", "This hold was already released")
        approval = rules.release_approval(
            placed_by=hold.placed_by_id,
            actor_id=actor.pk,
            second_person=Policy.load().hold_release_second_person,
            at=timezone.now(),
            reason=note.strip(),
            reason_code=reason.code,
        )
        return BatchHoldRelease.objects.create(
            hold=hold,
            reason_code=reason,
            note=approval.reason[:500],
            released_by=actor,
            released_at=approval.at,
        )
