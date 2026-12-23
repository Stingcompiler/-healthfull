"""Lines that wait for a transfer to be confirmed, as the departments' screens show them
(ADR 0033): who waits, for what and since when. No prices and no payment amounts.

One shape for every screen: the pharmacy, the lab and the procedure desk each serve it from
their own router, under their own permission.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from django.db.models import Q
from ninja import Schema

from apps.orders import services as orders
from apps.patients.schemas import PatientBriefOut

__all__ = ["AwaitingLineOut", "awaiting_lines"]

#: Most lines one screen lists; the oldest payment comes first.
_LIMIT = 200


class AwaitingServiceOut(Schema):
    id: int
    code: str
    name_ar: str
    name_en: str


class AwaitingLineOut(Schema):
    """A paid line whose transfer is not confirmed yet: no work starts on it."""

    id: int
    service: AwaitingServiceOut
    kind: str
    quantity: int
    patient: PatientBriefOut
    visit_id: int
    visit_number: str
    paid_at: datetime | None


def awaiting_lines(kinds: Iterable[str], *, q: str | None = None) -> list[dict[str, Any]]:
    """The waiting lines of ``kinds``, oldest payment first; searched like the work lists, by
    file or visit number or the patient's name."""
    qs = orders.awaiting_confirmation(kinds).select_related("service", "visit__patient")
    term = (q or "").strip()
    if term:
        qs = qs.filter(
            Q(visit__number__iexact=term)
            | Q(visit__patient__file_no__icontains=term)
            | Q(visit__patient__full_name_ar__icontains=term)
            | Q(visit__patient__full_name_en__icontains=term)
        )
    return [
        {
            "id": line.pk,
            "service": line.service,
            "kind": line.kind,
            "quantity": orders.whole_quantity(line.quantity),
            "patient": line.visit.patient,
            "visit_id": line.visit_id,
            "visit_number": line.visit.number,
            "paid_at": line.settled_at,
        }
        for line in qs[:_LIMIT]
    ]
