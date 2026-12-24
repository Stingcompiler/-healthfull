"""``/api/pharmacy/temperature``: readings by hand, their gaps, and the review after an
excursion (FEATURES 8.18, ADR 0037)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.http import HttpRequest
from ninja import Query, Router, Status
from ninja.errors import AuthenticationError

from api.permissions import require_perm
from api.schemas import ERROR_RESPONSES, ErrorOut
from apps.core.models import User
from apps.pharmacy import temperature as tp
from apps.pharmacy import temperature_queries as queries
from apps.pharmacy.models import Store, TemperaturePoint, TemperatureReading
from apps.pharmacy.temperature_schemas import (
    TemperatureAffectedOut,
    TemperatureCorrectionIn,
    TemperatureLogOut,
    TemperaturePointIn,
    TemperaturePointOut,
    TemperaturePointUpdate,
    TemperatureReadingIn,
    TemperatureReviewIn,
)

temperature_router = Router()

_READ = {**ERROR_RESPONSES, 404: ErrorOut}


def _user(request: HttpRequest) -> User:
    user = request.user
    if not isinstance(user, User):  # pragma: no cover - the router's auth guarantees a User
        raise AuthenticationError()
    return user


@temperature_router.get(
    "/points",
    response={200: list[TemperaturePointOut], **_READ},
    operation_id="pharmacy_list_temperature_points",
    summary="Fridges and stores whose temperature is read, with their last reading",
)
@require_perm("pharmacy.view_temperature")
def list_points(request: HttpRequest) -> Any:
    return queries.points()


@temperature_router.post(
    "/points",
    response={201: TemperaturePointOut, **_READ},
    operation_id="pharmacy_create_temperature_point",
    summary="Add a fridge or store with its limits",
)
@require_perm("pharmacy.manage_temperature_points")
def create_point(request: HttpRequest, payload: TemperaturePointIn) -> Any:
    point = tp.create_point(
        actor=_user(request),
        store=Store.objects.get(pk=payload.store_id),
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        storage=payload.storage,
        min_c=Decimal(payload.min_c),
        max_c=Decimal(payload.max_c),
        check_every_hours=payload.check_every_hours,
    )
    return Status(201, queries.point_detail(point.pk))


@temperature_router.put(
    "/points/{point_id}",
    response={200: TemperaturePointOut, **_READ},
    operation_id="pharmacy_update_temperature_point",
    summary="Change a place's name, limits and interval, or stop reading it",
)
@require_perm("pharmacy.manage_temperature_points")
def update_point(request: HttpRequest, point_id: int, payload: TemperaturePointUpdate) -> Any:
    tp.update_point(
        TemperaturePoint.objects.get(pk=point_id),
        actor=_user(request),
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        storage=payload.storage,
        min_c=Decimal(payload.min_c),
        max_c=Decimal(payload.max_c),
        check_every_hours=payload.check_every_hours,
        active=payload.active,
    )
    return queries.point_detail(point_id)


@temperature_router.get(
    "/points/{point_id}/log",
    response={200: TemperatureLogOut, **_READ},
    operation_id="pharmacy_get_temperature_log",
    summary="Readings, gaps and reviews of a place",
)
@require_perm("pharmacy.view_temperature")
def get_log(request: HttpRequest, point_id: int, days: int = Query(7, ge=1, le=366)) -> Any:
    return queries.log(point_id, days=days)


@temperature_router.post(
    "/points/{point_id}/readings",
    response={201: TemperaturePointOut, **_READ},
    operation_id="pharmacy_record_temperature",
    summary="Enter a reading, now or afterwards (marked late)",
)
@require_perm("pharmacy.record_temperature")
def record_reading(request: HttpRequest, point_id: int, payload: TemperatureReadingIn) -> Any:
    tp.record_reading(
        TemperaturePoint.objects.get(pk=point_id),
        actor=_user(request),
        temperature_c=Decimal(payload.temperature_c),
        read_at=payload.read_at,
        note=payload.note,
    )
    return Status(201, queries.point_detail(point_id))


@temperature_router.post(
    "/readings/{reading_id}/correct",
    response={201: TemperaturePointOut, **_READ},
    operation_id="pharmacy_correct_temperature",
    summary="Replace a wrong reading by a new one; the first stays in the log",
)
@require_perm("pharmacy.record_temperature")
def correct_reading(request: HttpRequest, reading_id: int, payload: TemperatureCorrectionIn) -> Any:
    correction = tp.correct_reading(
        TemperatureReading.objects.get(pk=reading_id),
        actor=_user(request),
        temperature_c=Decimal(payload.temperature_c),
        read_at=payload.read_at,
        note=payload.note,
    )
    return Status(201, queries.point_detail(correction.point_id))


@temperature_router.get(
    "/points/{point_id}/affected",
    response={200: TemperatureAffectedOut, **_READ},
    operation_id="pharmacy_list_temperature_affected",
    summary="The stock kept at a place, for a person to decide what to hold",
)
@require_perm("pharmacy.hold_batch")
def list_affected(request: HttpRequest, point_id: int) -> Any:
    return queries.affected(point_id)


@temperature_router.post(
    "/points/{point_id}/review",
    response={201: TemperaturePointOut, **_READ},
    operation_id="pharmacy_review_temperature",
    summary="Hold the chosen batches after an excursion or a gap, or record why none is held",
)
@require_perm("pharmacy.hold_batch")
def review(request: HttpRequest, point_id: int, payload: TemperatureReviewIn) -> Any:
    tp.review_point(
        TemperaturePoint.objects.get(pk=point_id),
        actor=_user(request),
        batch_ids=payload.batch_ids,
        through_id=payload.through_id,
        note=payload.note,
    )
    return Status(201, queries.point_detail(point_id))
