"""The temperature log of stores and fridges (FEATURES 8.18, ADR 0037).

Off until used: without a :class:`TemperaturePoint` nothing here alerts anybody. Readings are
entered by hand and never change; a wrong one is answered by a correction, and the *effective*
reading is the last of such a chain. Limits, lateness and gaps are ``domain.cold_chain``.

An effective reading outside its limits is an excursion until a person reviews it. The review
is offered the stock kept there and holds what that person ticks; the program never says a
medicine is spoiled or good.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

import pghistory
from django.db import transaction
from django.db.models import Max, QuerySet
from django.utils import timezone

from apps.core.models import ReasonCode, User
from apps.core.services import notify_kind, require_permission
from apps.pharmacy import holds as bh
from apps.pharmacy.models import (
    BatchHold,
    ReviewDecision,
    StockBalance,
    Storage,
    Store,
    TemperaturePoint,
    TemperatureReading,
    TemperatureReview,
)
from domain import cold_chain as cc
from domain.errors import DomainError

__all__ = [
    "PointState",
    "affected_stock",
    "correct_reading",
    "create_point",
    "effective",
    "gaps",
    "is_late",
    "overdue_points",
    "point_states",
    "record_reading",
    "review_point",
    "update_point",
]

#: The reason of the holds a review places.
TEMPERATURE_REASON = "TEMPERATURE"


# --- places -----------------------------------------------------------------------------------


def _checked_names(name_ar: str, name_en: str) -> tuple[str, str]:
    ar, en = name_ar.strip(), name_en.strip()
    if not ar and not en:
        raise DomainError("NAME_REQUIRED", "Name the place")
    return (ar or en)[:150], (en or ar)[:150]


def create_point(
    *,
    actor: User,
    store: Store,
    name_ar: str = "",
    name_en: str = "",
    storage: str = Storage.FRIDGE,
    min_c: Decimal,
    max_c: Decimal,
    check_every_hours: int | None = None,
) -> TemperaturePoint:
    """A place to read, with its limits. From here on it can alert (never before).

    Raises:
        PermissionDenied: without ``pharmacy.manage_temperature_points``.
        DomainError: ``STORE_INACTIVE``, ``NAME_REQUIRED``, ``TEMPERATURE_INVALID``,
            ``TEMPERATURE_LIMITS_INVALID``, ``CHECK_INTERVAL_INVALID``.
    """
    require_permission(actor, "pharmacy.manage_temperature_points")
    if not store.active:
        raise DomainError("STORE_INACTIVE", "The store is inactive")
    ar, en = _checked_names(name_ar, name_en)
    limits = cc.Limits(min_c, max_c)
    every = cc.check_interval(check_every_hours)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="temperature point"):
        return TemperaturePoint.objects.create(
            store=store,
            name_ar=ar,
            name_en=en,
            storage=Storage(storage),
            min_c=limits.low,
            max_c=limits.high,
            check_every_hours=every,
            expected_since=timezone.now() if every is not None else None,
        )


def update_point(
    point: TemperaturePoint,
    *,
    actor: User,
    name_ar: str,
    name_en: str,
    storage: str,
    min_c: Decimal,
    max_c: Decimal,
    check_every_hours: int | None,
    active: bool,
) -> TemperaturePoint:
    """Change a place. Past readings keep the limits they were judged by; the change itself
    is in the audit trail."""
    require_permission(actor, "pharmacy.manage_temperature_points")
    ar, en = _checked_names(name_ar, name_en)
    limits = cc.Limits(min_c, max_c)
    every = cc.check_interval(check_every_hours)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="temperature point"):
        locked = TemperaturePoint.objects.select_for_update().get(pk=point.pk)
        starts = every is not None and active
        if starts and (locked.check_every_hours is None or not locked.active):
            # Nobody was asked to read it until now: that time is not a gap.
            locked.expected_since = timezone.now()
        locked.name_ar, locked.name_en = ar, en
        locked.storage = Storage(storage)
        locked.min_c, locked.max_c = limits.low, limits.high
        locked.check_every_hours = every
        locked.active = active
        locked.save()
    return locked


# --- readings ---------------------------------------------------------------------------------


def _lock_point(point_id: int) -> TemperaturePoint:
    # Readings of a place are written one after another, so their ids are in the order they
    # were entered and "reviewed up to reading n" has one meaning.
    return TemperaturePoint.objects.select_for_update().get(pk=point_id)


def _taken(read_at: datetime, now: datetime) -> datetime:
    """The time a person typed, in the center's time when it names no zone."""
    aware = timezone.make_aware(read_at) if timezone.is_naive(read_at) else read_at
    return cc.check_read_at(aware, now)


def record_reading(
    point: TemperaturePoint,
    *,
    actor: User,
    temperature_c: Decimal,
    read_at: datetime | None = None,
    note: str = "",
) -> TemperatureReading:
    """Enter what the thermometer showed, now or (marked late) some time ago.

    Raises:
        PermissionDenied: without ``pharmacy.record_temperature``.
        DomainError: ``TEMPERATURE_POINT_INACTIVE``, ``TEMPERATURE_INVALID``,
            ``READING_IN_FUTURE``, ``READING_TOO_OLD``.
    """
    require_permission(actor, "pharmacy.record_temperature")
    value = cc.temperature(temperature_c)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="temperature reading"):
        locked = _lock_point(point.pk)
        if not locked.active:
            raise DomainError("TEMPERATURE_POINT_INACTIVE", "This place is no longer read")
        now = timezone.now()
        reading = TemperatureReading.objects.create(
            point=locked,
            temperature_c=value,
            min_c=locked.min_c,
            max_c=locked.max_c,
            read_at=now if read_at is None else _taken(read_at, now),
            recorded_at=now,
            recorded_by=actor,
            note=note.strip()[:300],
        )
        _alert(locked, reading)
    return reading


def correct_reading(
    reading: TemperatureReading,
    *,
    actor: User,
    temperature_c: Decimal,
    note: str,
    read_at: datetime | None = None,
) -> TemperatureReading:
    """Answer a wrong reading with a new one; the first stays in the log, marked corrected.

    The correction is judged by the limits of the reading it corrects.

    Raises:
        PermissionDenied: without ``pharmacy.record_temperature``.
        DomainError: ``REASON_REQUIRED`` (say what was wrong), ``READING_ALREADY_CORRECTED``,
            ``TEMPERATURE_INVALID``, ``READING_IN_FUTURE``, ``READING_TOO_OLD``.
    """
    require_permission(actor, "pharmacy.record_temperature")
    value = cc.temperature(temperature_c)
    if not note.strip():
        raise DomainError("REASON_REQUIRED", "Say what was wrong with the reading")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="temperature correction"):
        locked = _lock_point(reading.point_id)
        if TemperatureReading.objects.filter(corrects=reading).exists():
            raise DomainError(
                "READING_ALREADY_CORRECTED", "This reading was corrected; correct the new one"
            )
        now = timezone.now()
        taken = reading.read_at if read_at is None else _taken(read_at, now)
        correction = TemperatureReading.objects.create(
            point=locked,
            temperature_c=value,
            min_c=reading.min_c,
            max_c=reading.max_c,
            read_at=taken,
            recorded_at=now,
            recorded_by=actor,
            note=note.strip()[:300],
            corrects=reading,
        )
        _alert(locked, correction)
    return correction


def breach(reading: TemperatureReading) -> cc.Breach | None:
    return cc.Limits(reading.min_c, reading.max_c).breach(reading.temperature_c)


def is_late(reading: TemperatureReading) -> bool:
    """Whether it was written down long after it was taken. A correction is late only when
    the reading it corrects was."""
    first = reading
    while first.corrects is not None:
        first = first.corrects
    return cc.is_late(reading.read_at, first.recorded_at)


def _alert(point: TemperaturePoint, reading: TemperatureReading) -> None:
    if breach(reading) is None:
        return
    last = _last_review(point.pk)
    # One alert per excursion: the next one follows the next review.
    notify_kind(
        "temperature_excursion",
        dedupe_key=f"temperature_excursion:{point.pk}:{last.pk if last else 0}",
        point_id=point.pk,
        name_ar=point.name_ar,
        name_en=point.name_en,
        temperature_c=str(reading.temperature_c),
    )


def effective(readings: QuerySet[TemperatureReading]) -> QuerySet[TemperatureReading]:
    """Readings nobody corrected."""
    return readings.filter(corrected_by__isnull=True)


# --- state ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PointState:
    point: TemperaturePoint
    last: TemperatureReading | None
    #: Effective readings outside the limits that nobody reviewed.
    open_breaches: int
    #: The time since the last reading, when it is longer than it should be.
    gap: cc.Gap | None

    @property
    def due_at(self) -> datetime | None:
        """When the next reading is expected."""
        if self.point.check_every_hours is None or not self.point.active:
            return None
        start = _expected_from(self.point)
        if self.last is not None:
            start = max(start, self.last.read_at)
        return start + timedelta(hours=self.point.check_every_hours)


def _expected_from(point: TemperaturePoint) -> datetime:
    return point.expected_since or point.created_at


def _last_review(point_id: int) -> TemperatureReview | None:
    return TemperatureReview.objects.filter(point_id=point_id).order_by("-id").first()


def open_breaches(point_id: int) -> list[TemperatureReading]:
    """The effective readings outside the limits that no review answered, oldest first."""
    last = (
        TemperatureReview.objects.filter(point_id=point_id, through__isnull=False)
        .order_by("-through_id")
        .values_list("through_id", flat=True)
        .first()
    )
    qs = effective(TemperatureReading.objects.filter(point_id=point_id, id__gt=last or 0))
    return [r for r in qs.order_by("read_at", "id") if breach(r) is not None]


def gaps(
    point: TemperaturePoint, *, since: datetime, until: datetime | None = None
) -> list[cc.Gap]:
    """The gaps of a place that end after ``since``."""
    now = until or timezone.now()
    good = effective(point.readings.all())
    before = good.filter(read_at__lte=since).aggregate(t=Max("read_at"))["t"]
    taken = list(good.filter(read_at__gt=since, read_at__lte=now).values_list("read_at", flat=True))
    expected = _expected_from(point)
    start = expected if before is None else max(expected, before)
    # A place no longer read has no gap that is still growing.
    end = now if point.active else max([*taken, start])
    return cc.log_gaps(taken, point.check_every_hours, start, end)


def point_states(points: Iterable[TemperaturePoint] | None = None) -> list[PointState]:
    chosen = (
        points
        if points is not None
        else TemperaturePoint.objects.filter(active=True).select_related("store")
    )
    now = timezone.now()
    out = []
    for point in chosen:
        last = (
            effective(point.readings.all())
            .select_related("recorded_by", "corrects")
            .order_by("-read_at", "-id")
            .first()
        )
        growing = [g for g in gaps(point, since=now, until=now) if g.open]
        out.append(
            PointState(point, last, len(open_breaches(point.pk)), growing[-1] if growing else None)
        )
    return out


def overdue_points() -> list[PointState]:
    """Places nobody has read for longer than asked."""
    return [s for s in point_states() if s.gap is not None]


# --- review -----------------------------------------------------------------------------------


def affected_stock(point: TemperaturePoint) -> QuerySet[StockBalance]:
    """Stock on hand in the place's store whose storage type is the place's."""
    return (
        StockBalance.objects.filter(
            store_id=point.store_id, item__storage=point.storage, qty_base__gt=0
        )
        .select_related("batch", "item", "store")
        .order_by("item__generic_name", "batch__expiry_date", "batch_id")
    )


def review_point(
    point: TemperaturePoint,
    *,
    actor: User,
    batch_ids: Collection[int],
    through_id: int | None,
    note: str = "",
) -> tuple[TemperatureReview, list[BatchHold]]:
    """A person's decision about what is kept at ``point``: hold these batches, or none.

    ``through_id`` is the last reading they had seen; excursions entered after it stay open.
    A note is needed when something kept there is not held: why it may still be given is the
    pharmacist's judgement, and it is written down.

    Raises:
        PermissionDenied: without ``pharmacy.hold_batch``.
        DomainError: ``READING_UNKNOWN`` (not a reading of this place), ``BATCH_NOT_AFFECTED``
            (a batch not kept there, or already on hold), ``REASON_REQUIRED``.
    """
    require_permission(actor, "pharmacy.hold_batch")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="temperature review"):
        locked = _lock_point(point.pk)
        through = None
        if through_id is not None:
            through = TemperatureReading.objects.filter(pk=through_id, point=locked).first()
            if through is None:
                raise DomainError("READING_UNKNOWN", "The reading is not of this place")
        chosen = set(batch_ids)
        kept = {bl.batch_id for bl in affected_stock(locked)}
        bh.lock_batches(kept | chosen)
        held = bh.held_stock(kept)
        free = {b for b in kept if not held.covers(b, locked.store_id)}
        if wrong := sorted(chosen - free):
            raise DomainError(
                "BATCH_NOT_AFFECTED",
                "The batch is not kept there any more, or is already on hold",
                batch_ids=wrong,
            )
        text = note.strip()
        if (free - chosen or not chosen) and not text:
            raise DomainError("REASON_REQUIRED", "Say why the other batches are not held")
        review = TemperatureReview.objects.create(
            point=locked,
            through=through,
            decision=ReviewDecision.HELD if chosen else ReviewDecision.NOT_HELD,
            note=text[:500],
            decided_by=actor,
            decided_at=timezone.now(),
        )
        placed: list[BatchHold] = []
        if chosen:
            placed = bh.place_on(
                sorted(chosen),
                store=locked.store,
                actor=actor,
                # The center may retire the reason from its lists; this hold still has it.
                reason=ReasonCode.objects.get(category="batch_hold", code=TEMPERATURE_REASON),
                note=text,
                review=review,
            )
            bh.tell_held(placed)
    return review, placed
