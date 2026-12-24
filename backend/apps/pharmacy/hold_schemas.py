"""Schemas of batches on hold (FEATURES 8.17, ADR 0037)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Field, Schema

from apps.pharmacy.schemas import (
    DispensePatientOut,
    PharmacyNameOut,
    PharmacyReasonOut,
    PharmacyUserRefOut,
    StorageCode,
)

HoldStatusCode = Literal["active", "released"]


class HoldBatchOut(Schema):
    batch_id: int
    batch_no: str
    expiry_date: date
    item_id: int
    item_name: str
    item_name_ar: str = Field(..., description="The Arabic generic name, else the Latin one")
    base_unit_name_ar: str
    base_unit_name_en: str
    storage: StorageCode


class BatchSearchOut(HoldBatchOut):
    """A batch to put on hold, also when none of it is left."""

    on_hand: int = Field(..., description="Base units in every store")
    stores: list[PharmacyNameOut] = Field(..., description="Where it is in stock")
    held: bool = Field(..., description="A hold already covers it somewhere")


class HoldTemperatureOut(Schema):
    """The place whose temperature led to the hold."""

    id: int
    name_ar: str
    name_en: str


class HoldReleaseOut(Schema):
    reason: PharmacyReasonOut
    note: str
    released_by: PharmacyUserRefOut
    released_at: datetime


class BatchHoldOut(Schema):
    id: int
    batch: HoldBatchOut
    store: PharmacyNameOut | None = Field(..., description="Null: every store")
    on_hand: int = Field(..., description="Base units it keeps back now")
    reason: PharmacyReasonOut
    note: str
    placed_by: PharmacyUserRefOut
    placed_at: datetime
    follows_id: int | None = Field(
        ..., description="The first hold, when this one came with units moved from its store"
    )
    temperature_point: HoldTemperatureOut | None
    release: HoldReleaseOut | None
    other_holds: int = Field(
        ..., description="Other holds still on the same units: releasing this one is not enough"
    )
    other_person_releases: bool = Field(
        ..., description="The reader placed it, so another person has to release it"
    )


class BatchHoldIn(Schema):
    batch_id: int
    store_id: int | None = Field(None, description="Empty: hold it in every store")
    reason: Annotated[str, Field(min_length=1, max_length=40)]
    note: Annotated[str, Field(max_length=500)] = ""


class HoldReleaseIn(Schema):
    reason: Annotated[str, Field(min_length=1, max_length=40)]
    note: Annotated[str, Field(max_length=500)] = ""


class RecipientDispenseOut(Schema):
    number: str
    dispensed_at: datetime
    store: PharmacyNameOut
    given: int
    returned: int


class HoldRecipientOut(Schema):
    """A patient who was given the batch."""

    patient: DispensePatientOut
    phone: str
    given: int = Field(..., description="Base units given")
    returned: int = Field(..., description="Base units brought back")
    last_given_at: datetime
    dispenses: list[RecipientDispenseOut]


class HoldRecipientsOut(Schema):
    batch: HoldBatchOut
    store: PharmacyNameOut | None = Field(..., description="Only what this store gave")
    recipients: list[HoldRecipientOut]
