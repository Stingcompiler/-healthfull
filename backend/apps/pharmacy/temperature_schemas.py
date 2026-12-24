"""Schemas of the temperature log (FEATURES 8.18, ADR 0037). Temperatures are Celsius strings
with one decimal."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from ninja import Field, Schema

from apps.pharmacy.hold_schemas import HoldBatchOut
from apps.pharmacy.schemas import (
    BatchHoldRefOut,
    PharmacyNameOut,
    PharmacyUserRefOut,
    StorageCode,
)

CelsiusStr = Annotated[str, Field(pattern=r"^-?[0-9]+\.[0-9]$", examples=["5.0"])]
#: A temperature typed by a person; the service judges whether it can be one.
CelsiusIn = Annotated[
    str, Field(pattern=r"^-?[0-9]{1,3}(\.[0-9])?$", max_length=6, examples=["5.4", "-18"])
]
Name = Annotated[str, Field(max_length=150)]


class TemperatureReadingOut(Schema):
    id: int
    temperature_c: CelsiusStr
    min_c: CelsiusStr = Field(..., description="The limits when it was read")
    max_c: CelsiusStr
    breach: Literal["below", "above"] | None = Field(..., description="Outside the limits")
    read_at: datetime
    recorded_at: datetime
    recorded_by: PharmacyUserRefOut
    late: bool = Field(..., description="Written down long after it was taken")
    note: str
    corrects_id: int | None = Field(..., description="The reading this one replaces")
    corrected: bool = Field(..., description="A later reading replaces this one")


class TemperatureGapOut(Schema):
    """Time nobody read the thermometer, longer than it should be."""

    start: datetime
    end: datetime
    open: bool = Field(..., description="Nobody has read it since")


class TemperatureReviewOut(Schema):
    id: int
    decision: Literal["held", "not_held"]
    note: str
    decided_by: PharmacyUserRefOut
    decided_at: datetime
    held: int = Field(..., description="Batches this review put on hold")


class TemperaturePointOut(Schema):
    id: int
    store: PharmacyNameOut
    name_ar: str
    name_en: str
    storage: StorageCode
    min_c: CelsiusStr
    max_c: CelsiusStr
    check_every_hours: int | None
    active: bool
    last_reading: TemperatureReadingOut | None
    due_at: datetime | None = Field(..., description="When the next reading is expected")
    gap: TemperatureGapOut | None = Field(..., description="The gap that is still growing")
    open_breaches: int = Field(
        ..., description="Readings outside the limits that nobody reviewed yet"
    )


class TemperatureLogOut(Schema):
    point: TemperaturePointOut
    days: int
    readings: list[TemperatureReadingOut]
    gaps: list[TemperatureGapOut]
    reviews: list[TemperatureReviewOut]


class TemperaturePointIn(Schema):
    store_id: int
    name_ar: Name = ""
    name_en: Name = ""
    storage: StorageCode = "fridge"
    min_c: CelsiusIn
    max_c: CelsiusIn
    check_every_hours: int | None = Field(None, description="Empty: no gaps are shown")


class TemperaturePointUpdate(Schema):
    name_ar: Name
    name_en: Name
    storage: StorageCode
    min_c: CelsiusIn
    max_c: CelsiusIn
    check_every_hours: int | None
    active: bool


class TemperatureReadingIn(Schema):
    temperature_c: CelsiusIn
    read_at: datetime | None = Field(None, description="Empty: now")
    note: Annotated[str, Field(max_length=300)] = ""


class TemperatureCorrectionIn(Schema):
    temperature_c: CelsiusIn
    read_at: datetime | None = Field(None, description="Empty: when the first was taken")
    note: Annotated[str, Field(max_length=300)] = Field(..., description="What was wrong")


class AffectedBatchOut(HoldBatchOut):
    on_hand: int
    hold: BatchHoldRefOut | None = Field(..., description="Set when it is already on hold")


class TemperatureAffectedOut(Schema):
    """What is kept at a place, for a person to decide about."""

    point: TemperaturePointOut
    through_id: int | None = Field(..., description="The last reading entered; send it back")
    breaches: list[TemperatureReadingOut]
    batches: list[AffectedBatchOut]
    other_storage: int = Field(
        ..., description="Batches of the store with another storage type, not listed"
    )


class TemperatureReviewIn(Schema):
    through_id: int | None = Field(..., description="From the list the person decided on")
    batch_ids: Annotated[list[int], Field(max_length=2000)] = Field(
        ..., description="The batches to hold; empty holds nothing"
    )
    note: Annotated[str, Field(max_length=500)] = ""
