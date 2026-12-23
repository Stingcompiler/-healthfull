"""Price list items from a sheet into a version of the list (FEATURES 5.2; ADR 0014, 0031).

The upload names the price list and when the prices start: with a day after today, or now
(``start_now`` with a ``reason``). An effective version never changes (invariant 6), so
confirm goes through the catalog services only:

* now: a new version copies the one effective at the moment of the confirmation and applies
  the imported prices (``catalog.derive_version``); it starts at that moment, not at the
  upload's;
* a version of that list already starting with that day (planned, not started) gets the
  imported prices (``catalog.set_prices``, which refuses a version that has started);
* otherwise a new version copies the one effective on that day and applies the imported
  prices (``catalog.derive_version``: one per day, never backdated).

All rows go in together: a refused version leaves nothing changed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from django.utils import timezone

from apps.catalog import services as catalog
from apps.catalog.models import PriceList, PriceListVersion, Service
from apps.core.models import User
from apps.imports.models import ImportJob, ImportRow, RowStatus
from apps.imports.rows import RowDraft
from domain import price_import as dpi
from domain.errors import DomainError
from domain.pricing import day_start

__all__ = ["COLUMNS", "DUPLICATE_HINTS", "clean_options", "confirm", "parse"]

COLUMNS = dpi.COLUMNS
DUPLICATE_HINTS = frozenset({"in_file"})


def clean_options(options: Mapping[str, Any], *, today: date) -> dict[str, Any]:
    """``price_list`` (code), and either ``effective_from`` (ISO date after today) or
    ``start_now`` ("true") with a ``reason``.

    Raises:
        DomainError: ``IMPORT_OPTION_REQUIRED``, ``IMPORT_OPTION_INVALID``,
            ``PRICE_LIST_UNKNOWN``, ``PRICE_LIST_INACTIVE``, ``PRICE_VERSION_BACKDATED``,
            ``PRICE_VERSION_START_REQUIRED`` (both a day and now), ``REASON_REQUIRED``.
    """
    code = str(options.get("price_list") or "").strip().upper()
    raw = str(options.get("effective_from") or "").strip()
    start_now = str(options.get("start_now") or "").strip().lower() == "true"
    if raw and start_now:
        raise DomainError(
            "PRICE_VERSION_START_REQUIRED", "Give the day the prices start, or start them now"
        )
    for name, value in (("price_list", code), ("effective_from", raw or start_now)):
        if not value:
            raise DomainError("IMPORT_OPTION_REQUIRED", "This import needs an option", option=name)
    plist = PriceList.objects.filter(code=code).first()
    if plist is None:
        raise DomainError("PRICE_LIST_UNKNOWN", "Unknown price list", price_list=code)
    if not plist.active:
        raise DomainError("PRICE_LIST_INACTIVE", "The price list is inactive")
    if start_now:
        reason = str(options.get("reason") or "").strip()
        if not reason:
            raise DomainError("REASON_REQUIRED", "A price change effective now needs a reason")
        return {"price_list": code, "start_now": True, "reason": reason[:300]}
    try:
        effective = date.fromisoformat(raw)
    except ValueError:
        raise DomainError(
            "IMPORT_OPTION_INVALID", "The start date is not a date", option="effective_from"
        ) from None
    if effective <= today:
        raise DomainError(
            "PRICE_VERSION_BACKDATED",
            "Imported prices go into a version that starts after today",
            effective_from=effective.isoformat(),
        )
    return {"price_list": code, "effective_from": effective.isoformat()}


def _target(
    options: Mapping[str, Any],
) -> tuple[PriceList, date | None, PriceListVersion | None]:
    """The list, the start day (None: now) and the version already planned for that day."""
    plist = PriceList.objects.get(code=options["price_list"])
    if options.get("start_now"):
        return plist, None, None
    effective = date.fromisoformat(str(options["effective_from"]))
    planned = PriceListVersion.objects.filter(
        price_list=plist, starts_at=day_start(effective, timezone.get_current_timezone())
    ).first()
    return plist, effective, planned


def _base_prices(options: Mapping[str, Any]) -> dict[int, Decimal]:
    plist, effective, planned = _target(options)
    if planned is not None:
        return catalog.version_prices(planned)
    at = (
        timezone.now()
        if effective is None
        else day_start(effective, timezone.get_current_timezone())
    )
    try:
        return catalog.version_prices(catalog.effective_version(plist, at))
    except DomainError as exc:
        if exc.code != "NO_EFFECTIVE_PRICE_LIST":
            raise
        return {}


def parse(
    rows: Sequence[tuple[int, Mapping[str, Any]]], *, options: Mapping[str, Any], today: date
) -> list[RowDraft]:
    codes = {
        str(v).strip().upper()
        for _, cells in rows
        if (v := cells.get("service_code")) not in (None, "")
    }
    services = {
        code.upper(): pk
        for pk, code in Service.objects.filter(code__in=codes).values_list("id", "code")
    }
    parsed = dpi.parse_rows(rows, services=services, current=_base_prices(options))
    return [
        RowDraft(row_no=r.row_no, data=r.data, errors=r.errors, warnings=r.warnings) for r in parsed
    ]


def confirm(
    job: ImportJob, rows: Sequence[ImportRow], *, actor: User, today: date
) -> dict[str, Any]:
    """Put the prices of ``rows`` (in sheet order, a later row wins) into the target version.

    Raises:
        DomainError: from the catalog services (``PRICE_VERSION_LOCKED``, ``INVALID_PRICE``,
            ``SERVICE_UNKNOWN``, ``PRICE_VERSION_BACKDATED``, ...); nothing is changed.
    """
    plist, effective, planned = _target(job.options)
    if effective is not None and effective <= today:
        raise DomainError(
            "PRICE_VERSION_BACKDATED",
            "Imported prices go into a version that starts after today, or now",
            effective_from=effective.isoformat(),
        )
    changes: dict[int, Decimal | None] = {}
    for row in rows:
        changes[int(row.data["service_id"])] = Decimal(str(row.data["price"]))
    if planned is not None:
        version = catalog.set_prices(planned, changes, actor=actor)
    else:
        version = catalog.derive_version(
            plist,
            effective_from=effective,
            start_now=effective is None,
            reason=str(job.options.get("reason") or ""),
            actor=actor,
            changes=changes,
            note=f"Excel import {job.pk}",
        )
    for row in rows:
        row.status = RowStatus.IMPORTED
        row.result_id = version.pk
        row.save(update_fields=["status", "result_id"])
    return {
        "version_id": version.pk,
        "price_list": plist.code,
        "effective_from": version.effective_from.isoformat(),
        "starts_at": version.starts_at.isoformat(),
    }
