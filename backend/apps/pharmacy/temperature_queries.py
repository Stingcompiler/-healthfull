"""Read services of the temperature log (FEATURES 8.18, ADR 0037)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from apps.pharmacy import holds as bh
from apps.pharmacy import temperature as tp
from apps.pharmacy.hold_queries import batch_shape
from apps.pharmacy.models import StockBalance, TemperaturePoint, TemperatureReading
from apps.pharmacy.queries import _name, _user, hold_ref
from domain.cold_chain import Gap

__all__ = ["affected", "log", "point_detail", "points"]


def _reading(r: TemperatureReading, *, corrected: bool = False) -> dict[str, Any]:
    breach = tp.breach(r)
    return {
        "id": r.pk,
        "temperature_c": str(r.temperature_c),
        "min_c": str(r.min_c),
        "max_c": str(r.max_c),
        "breach": None if breach is None else str(breach),
        "read_at": r.read_at,
        "recorded_at": r.recorded_at,
        "recorded_by": _user(r.recorded_by),
        "late": tp.is_late(r),
        "note": r.note,
        "corrects_id": r.corrects_id,
        "corrected": corrected,
    }


def _gap(gap: Gap) -> dict[str, Any]:
    return {"start": gap.start, "end": gap.end, "open": gap.open}


def _point(state: tp.PointState) -> dict[str, Any]:
    p = state.point
    return {
        "id": p.pk,
        "store": _name(p.store),
        "name_ar": p.name_ar,
        "name_en": p.name_en,
        "storage": p.storage,
        "min_c": str(p.min_c),
        "max_c": str(p.max_c),
        "check_every_hours": p.check_every_hours,
        "active": p.active,
        "last_reading": None if state.last is None else _reading(state.last),
        "due_at": state.due_at,
        "gap": None if state.gap is None else _gap(state.gap),
        "open_breaches": state.open_breaches,
    }


def points() -> list[dict[str, Any]]:
    """Every place, those still read first."""
    rows = TemperaturePoint.objects.select_related("store").order_by("-active", "store__code", "id")
    return [_point(s) for s in tp.point_states(rows)]


def point_detail(point_id: int) -> dict[str, Any]:
    point = TemperaturePoint.objects.select_related("store").get(pk=point_id)
    return _point(tp.point_states([point])[0])


def log(point_id: int, *, days: int) -> dict[str, Any]:
    """The last ``days`` of a place: every reading (corrected ones too), gaps and reviews."""
    point = TemperaturePoint.objects.select_related("store").get(pk=point_id)
    since = timezone.now() - timedelta(days=days)
    readings = (
        point.readings.filter(read_at__gte=since)
        .select_related("recorded_by", "corrects")
        .annotate(is_corrected=Exists(TemperatureReading.objects.filter(corrects=OuterRef("pk"))))
        .order_by("-read_at", "-id")
    )
    reviews = (
        point.reviews.filter(decided_at__gte=since)
        .select_related("decided_by")
        .annotate(held=Count("holds"))
        .order_by("-decided_at", "-id")
    )
    return {
        "point": _point(tp.point_states([point])[0]),
        "days": days,
        "readings": [_reading(r, corrected=r.is_corrected) for r in readings],
        "gaps": [_gap(g) for g in reversed(tp.gaps(point, since=since))],
        "reviews": [
            {
                "id": r.pk,
                "decision": r.decision,
                "note": r.note,
                "decided_by": _user(r.decided_by),
                "decided_at": r.decided_at,
                "held": r.held,
            }
            for r in reviews
        ],
    }


def affected(point_id: int) -> dict[str, Any]:
    """What is kept at a place, with what is already on hold, for the review."""
    point = TemperaturePoint.objects.select_related("store").get(pk=point_id)
    kept = list(tp.affected_stock(point))
    held = bh.held_stock(bl.batch_id for bl in kept)
    others = StockBalance.objects.filter(
        ~Q(item__storage=point.storage), store_id=point.store_id, qty_base__gt=0
    ).count()
    last = point.readings.order_by("-id").values_list("pk", flat=True).first()
    return {
        "point": _point(tp.point_states([point])[0]),
        "through_id": last,
        "breaches": [_reading(r) for r in tp.open_breaches(point.pk)],
        "batches": [
            {
                **batch_shape(bl.batch),
                "on_hand": int(bl.qty_base),
                "hold": hold_ref(held.covering(bl.batch_id, bl.store_id)),
            }
            for bl in kept
        ],
        "other_storage": others,
    }
