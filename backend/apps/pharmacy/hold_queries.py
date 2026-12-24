"""Read services of batches on hold (FEATURES 8.17, ADR 0037)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from django.db.models import Case, Q, Sum, Value, When
from django.db.models.functions import Coalesce

from api.pagination import paginate
from apps.core.models import Policy, User
from apps.patients.models import Patient
from apps.pharmacy import holds as bh
from apps.pharmacy.models import (
    Batch,
    BatchHold,
    BatchHoldRelease,
    DispenseLine,
    StockBalance,
)
from apps.pharmacy.queries import (
    _item_name,
    _item_name_ar,
    _matching_items,
    _name,
    _patient,
    _reason,
    _user,
)

__all__ = ["hold_detail", "holds", "recipients", "search_batches"]

SEARCH_LIMIT = 30


def batch_shape(batch: Batch) -> dict[str, Any]:
    item = batch.item
    return {
        "batch_id": batch.pk,
        "batch_no": batch.batch_no,
        "expiry_date": batch.expiry_date,
        "item_id": item.pk,
        "item_name": _item_name(item),
        "item_name_ar": _item_name_ar(item),
        "base_unit_name_ar": item.base_unit_name_ar,
        "base_unit_name_en": item.base_unit_name_en,
        "storage": item.storage,
    }


def _rows(holds: Sequence[BatchHold], *, reader: User) -> list[dict[str, Any]]:
    second_person = Policy.load().hold_release_second_person
    stock: dict[int, dict[int, int]] = defaultdict(dict)
    for batch_id, store_id, qty in StockBalance.objects.filter(
        batch_id__in={h.batch_id for h in holds}, qty_base__gt=0
    ).values_list("batch_id", "store_id", "qty_base"):
        stock[batch_id][store_id] = int(qty)
    active = bh.held_stock(h.batch_id for h in holds)
    out = []
    for hold in holds:
        kept = stock[hold.batch_id]
        also = [
            h
            for h in active.by_batch.get(hold.batch_id, ())
            if h.pk != hold.pk
            and (None in (h.store_id, hold.store_id) or h.store_id == hold.store_id)
        ]
        release: BatchHoldRelease | None = getattr(hold, "release", None)
        point = hold.review.point if hold.review is not None else None
        out.append(
            {
                "id": hold.pk,
                "batch": batch_shape(hold.batch),
                "store": None if hold.store is None else _name(hold.store),
                "on_hand": (
                    0
                    if release is not None
                    else sum(kept.values())
                    if hold.store_id is None
                    else kept.get(hold.store_id, 0)
                ),
                "reason": _reason(hold.reason_code),
                "note": hold.note,
                "placed_by": _user(hold.placed_by),
                "placed_at": hold.placed_at,
                "follows_id": hold.follows_id,
                "temperature_point": (
                    None
                    if point is None
                    else {"id": point.pk, "name_ar": point.name_ar, "name_en": point.name_en}
                ),
                "release": (
                    None
                    if release is None
                    else {
                        "reason": _reason(release.reason_code),
                        "note": release.note,
                        "released_by": _user(release.released_by),
                        "released_at": release.released_at,
                    }
                ),
                "other_holds": len(also),
                "other_person_releases": second_person and hold.placed_by_id == reader.pk,
            }
        )
    return out


_HOLDS = BatchHold.objects.select_related(
    "batch__item",
    "store",
    "reason_code",
    "placed_by",
    "review__point",
    "release__reason_code",
    "release__released_by",
)


def holds(
    *, reader: User, status: str | None, q: str | None, page: int, page_size: int
) -> dict[str, Any]:
    """Holds, newest first: those still on, those released, or both."""
    qs = _HOLDS.order_by("-placed_at", "-id")
    if status is not None:
        qs = qs.filter(release__isnull=status == "active")
    term = (q or "").strip()
    if term:
        qs = qs.filter(
            Q(batch__batch_no__icontains=term)
            | Q(batch__item__in=_matching_items(term).values("pk"))
        )
    result = paginate(qs, page, page_size)
    result["items"] = _rows(result["items"], reader=reader)
    return result


def hold_detail(hold_id: int, *, reader: User) -> dict[str, Any]:
    (row,) = _rows([_HOLDS.get(pk=hold_id)], reader=reader)
    return row


def search_batches(q: str) -> list[dict[str, Any]]:
    """Batches by number or item, also those with nothing left: a recall may come late.

    What is in stock comes first, then the earliest expiry.
    """
    term = q.strip()
    if not term:
        return []
    batches = list(
        Batch.objects.filter(
            Q(batch_no__icontains=term) | Q(item__in=_matching_items(term).values("pk"))
        )
        .select_related("item")
        .annotate(total=Coalesce(Sum("balances__qty_base"), Value(Decimal(0))))
        .annotate(empty=Case(When(total__gt=0, then=Value(0)), default=Value(1)))
        .order_by("empty", "expiry_date", "id")[:SEARCH_LIMIT]
    )
    held = bh.held_stock(b.pk for b in batches)
    stores: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for bl in (
        StockBalance.objects.filter(batch__in=batches, qty_base__gt=0)
        .select_related("store")
        .order_by("store__code")
    ):
        stores[bl.batch_id].append(_name(bl.store))
    return [
        {
            **batch_shape(b),
            "on_hand": int(b.total),
            "stores": stores[b.pk],
            "held": b.pk in held.by_batch,
        }
        for b in batches
    ]


def _living_files(patient_ids: Iterable[int]) -> dict[int, Patient]:
    """The file each patient has now: a merged file stands for the one it went into."""
    found: dict[int, Patient] = {}
    out: dict[int, Patient] = {}
    wanted = set(patient_ids)
    while wanted:
        found |= {p.pk: p for p in Patient.objects.filter(pk__in=wanted)}
        wanted = {
            p.merged_into_id
            for p in found.values()
            if p.merged_into_id is not None and p.merged_into_id not in found
        }
    for pk in patient_ids:
        patient = found[pk]
        while patient.merged_into_id is not None:
            patient = found[patient.merged_into_id]
        out[pk] = patient
    return out


def recipients(hold_id: int) -> dict[str, Any]:
    """The patients who were given the held batch, the most recent first (the recall list).

    For a hold of one store only what that store gave (and the store its units came from): the
    same batch kept elsewhere was not in the fridge that failed. A patient whose units all came
    back stays on the list, with what they returned.
    """
    hold = _HOLDS.select_related("follows__store").get(pk=hold_id)
    lines = (
        DispenseLine.objects.filter(batch_id=hold.batch_id)
        .select_related("dispense__store", "dispense__visit")
        .prefetch_related("returns")
        .order_by("-dispense__dispensed_at", "-id")
    )
    if hold.store_id is not None:
        stores = {hold.store_id}
        if hold.follows is not None and hold.follows.store_id is not None:
            stores.add(hold.follows.store_id)
        lines = lines.filter(dispense__store_id__in=stores)
    rows = list(lines)
    files = _living_files({ln.dispense.visit.patient_id for ln in rows})
    by_patient: dict[int, dict[str, Any]] = {}
    for ln in rows:
        patient = files[ln.dispense.visit.patient_id]
        given = int(ln.qty_base)
        returned = sum(int(r.qty_base) for r in ln.returns.all())
        entry = by_patient.setdefault(
            patient.pk,
            {
                "patient": _patient(patient),
                "phone": patient.phone,
                "given": 0,
                "returned": 0,
                "last_given_at": ln.dispense.dispensed_at,
                "dispenses": [],
            },
        )
        entry["given"] += given
        entry["returned"] += returned
        entry["dispenses"].append(
            {
                "number": ln.dispense.number,
                "dispensed_at": ln.dispense.dispensed_at,
                "store": _name(ln.dispense.store),
                "given": given,
                "returned": returned,
            }
        )
    return {
        "batch": batch_shape(hold.batch),
        "store": None if hold.store is None else _name(hold.store),
        "recipients": list(by_patient.values()),
    }
