"""``/api/pharmacy/holds``: suspect batches kept from being given (FEATURES 8.17, ADR 0037)."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest
from ninja import Query, Router, Status
from ninja.errors import AuthenticationError

from api.pagination import PageParams
from api.permissions import check_perm, require_perm
from api.schemas import ERROR_RESPONSES, ErrorOut, Page
from apps.core.models import User
from apps.pharmacy import hold_queries, holds
from apps.pharmacy.hold_schemas import (
    BatchHoldIn,
    BatchHoldOut,
    BatchSearchOut,
    HoldRecipientsOut,
    HoldReleaseIn,
    HoldStatusCode,
)
from apps.pharmacy.models import Batch, BatchHold, Store

hold_router = Router()

_READ = {**ERROR_RESPONSES, 404: ErrorOut}


def _user(request: HttpRequest) -> User:
    user = request.user
    if not isinstance(user, User):  # pragma: no cover - the router's auth guarantees a User
        raise AuthenticationError()
    return user


@hold_router.get(
    "/batches",
    response={200: list[BatchSearchOut], **_READ},
    operation_id="pharmacy_search_batches",
    summary="Batches by number, item or barcode, also those with nothing left",
)
@require_perm("pharmacy.view")
def search_batches(request: HttpRequest, q: str = Query(..., min_length=1, max_length=200)) -> Any:
    return hold_queries.search_batches(q)


@hold_router.get(
    "/holds",
    response={200: Page[BatchHoldOut], **_READ},
    operation_id="pharmacy_list_holds",
    summary="Batches on hold and released, newest first",
)
@require_perm("pharmacy.view")
def list_holds(
    request: HttpRequest,
    params: Query[PageParams],
    status: HoldStatusCode | None = None,
) -> Any:
    return hold_queries.holds(
        reader=_user(request),
        status=status,
        q=params.q,
        page=params.page,
        page_size=params.page_size,
    )


@hold_router.post(
    "/holds",
    response={201: BatchHoldOut, **_READ},
    operation_id="pharmacy_hold_batch",
    summary="Put a batch on hold in one store or in every store",
)
@require_perm("pharmacy.hold_batch")
def hold_batch(request: HttpRequest, payload: BatchHoldIn) -> Any:
    actor = _user(request)
    hold = holds.place_hold(
        batch=Batch.objects.get(pk=payload.batch_id),
        store=None if payload.store_id is None else Store.objects.get(pk=payload.store_id),
        actor=actor,
        reason_code=payload.reason,
        note=payload.note,
    )
    return Status(201, hold_queries.hold_detail(hold.pk, reader=actor))


@hold_router.get(
    "/holds/{hold_id}",
    response={200: BatchHoldOut, **_READ},
    operation_id="pharmacy_get_hold",
    summary="One hold: who placed it, why, and its release",
)
@require_perm("pharmacy.view")
def get_hold(request: HttpRequest, hold_id: int) -> Any:
    return hold_queries.hold_detail(hold_id, reader=_user(request))


@hold_router.post(
    "/holds/{hold_id}/release",
    response={200: BatchHoldOut, **_READ},
    operation_id="pharmacy_release_hold",
    summary="Release a hold with a reason (another person than the one who placed it)",
)
@require_perm("pharmacy.release_hold")
def release_hold(request: HttpRequest, hold_id: int, payload: HoldReleaseIn) -> Any:
    actor = _user(request)
    holds.release_hold(
        BatchHold.objects.get(pk=hold_id),
        actor=actor,
        reason_code=payload.reason,
        note=payload.note,
    )
    return hold_queries.hold_detail(hold_id, reader=actor)


@hold_router.get(
    "/holds/{hold_id}/recipients",
    response={200: HoldRecipientsOut, **_READ},
    operation_id="pharmacy_list_hold_recipients",
    summary="The patients who were given the batch (needs patients.view as well)",
)
@require_perm("pharmacy.view")
def hold_recipients(request: HttpRequest, hold_id: int) -> Any:
    check_perm(request, "patients.view")
    return hold_queries.recipients(hold_id)
