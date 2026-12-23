"""Schemas of ``/api/doctor_shares`` (FEATURES 5.14, 12.12). Money is a decimal string with two
places (ARCHITECTURE 4.3); every class starts with ``DoctorShare`` so that no OpenAPI component
collides with another app's."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Field, Schema

DoctorShareMoney = Annotated[str, Field(pattern=r"^-?[0-9]+\.[0-9]{2}$", examples=["400.00"])]
#: An amount or a percentage typed by a person; ``domain.money`` judges it.
DoctorShareNumberIn = Annotated[
    str,
    Field(
        min_length=1,
        max_length=20,
        pattern=r"^[^.٫]*(?:[.٫]\S{0,2})?\s*$",
        examples=["40", "2500.50"],
    ),
]
DoctorShareKind = Literal["consultation", "lab", "procedure"]
DoctorShareMethod = Literal["percent", "fixed"]
DoctorShareBasis = Literal["billed", "collected"]


class DoctorShareDoctorOut(Schema):
    id: int
    name_ar: str
    name_en: str
    department_ar: str
    department_en: str
    active: bool


class DoctorShareServiceOut(Schema):
    id: int
    code: str
    name_ar: str
    name_en: str
    kind: DoctorShareKind


class DoctorShareUserOut(Schema):
    id: int
    username: str
    full_name_ar: str
    full_name_en: str


class DoctorSharePatientOut(Schema):
    id: int
    file_no: str
    full_name_ar: str
    full_name_en: str


class DoctorShareOptionsOut(Schema):
    doctors: list[DoctorShareDoctorOut]
    services: list[DoctorShareServiceOut]


# --- rules -----------------------------------------------------------------------------------


class DoctorShareTermsOut(Schema):
    method: DoctorShareMethod
    percent: DoctorShareMoney | None
    amount: DoctorShareMoney | None = Field(..., description="Per unit, for a fixed share.")
    basis: DoctorShareBasis


class DoctorShareRuleOut(DoctorShareTermsOut):
    id: int
    state: Literal["active", "upcoming", "ended"]
    doctor: DoctorShareDoctorOut | None = Field(..., description="Null: every doctor.")
    service_kind: DoctorShareKind
    service: DoctorShareServiceOut | None = Field(..., description="Null: the whole kind.")
    starts_on: date
    ends_on: date | None = Field(..., description="Last day covered.")
    note: str
    created_by: DoctorShareUserOut
    created_at: datetime
    ended_by: DoctorShareUserOut | None


class DoctorShareRuleIn(Schema):
    doctor_id: int | None = Field(None, description="Leave out for every doctor.")
    service_id: int | None = None
    service_kind: DoctorShareKind | None = Field(
        None, description="Every service of a kind, when no service is given."
    )
    method: DoctorShareMethod
    percent: DoctorShareNumberIn | None = None
    amount: DoctorShareNumberIn | None = None
    basis: DoctorShareBasis
    starts_on: date
    ends_on: date | None = None
    note: str = Field("", max_length=300)
    replace: bool = Field(
        False, description="End the rule of the same doctor and services the day before."
    )


class DoctorShareRuleEndIn(Schema):
    last_day: date


# --- statements ------------------------------------------------------------------------------


class DoctorShareStatementOut(Schema):
    id: int
    number: str | None = Field(..., description="Given at approval.")
    status: Literal["draft", "approved"]
    period_start: date
    period_end: date
    line_count: int
    waiting_count: int = Field(
        ..., description="Lines on a collected basis whose money had not all come in."
    )
    lines_total: DoctorShareMoney
    carried_in: DoctorShareMoney = Field(..., description="Zero or a negative balance.")
    net: DoctorShareMoney
    amount_due: DoctorShareMoney
    carried_out: DoctorShareMoney
    prepared_at: datetime
    approved_at: datetime | None


class DoctorShareMonthRowOut(Schema):
    doctor: DoctorShareDoctorOut
    statement: DoctorShareStatementOut | None
    draft_month: date | None = Field(..., description="An open draft of another month.")
    balance: DoctorShareMoney = Field(..., description="Owed to the doctor in the ledger now.")


class DoctorShareMonthOut(Schema):
    month: date
    month_over: bool
    has_rules: bool
    unassigned_count: int
    rows: list[DoctorShareMonthRowOut]
    shares_total: DoctorShareMoney
    due_total: DoctorShareMoney


class DoctorSharePrepareIn(Schema):
    month: date = Field(..., description="Any day of the month.")
    doctor_id: int | None = Field(None, description="Leave out for every doctor.")


class DoctorShareApproveIn(Schema):
    seen_net: DoctorShareMoney = Field(..., description="The net amount the approver saw.")


class DoctorShareByServiceOut(Schema):
    service: DoctorShareServiceOut
    lines: int
    units: int
    base_amount: DoctorShareMoney
    share: DoctorShareMoney
    center_amount: DoctorShareMoney


class DoctorShareChangesOut(Schema):
    """Later money and money taken back on lines of earlier statements."""

    lines: int
    added: DoctorShareMoney
    taken_back: DoctorShareMoney


class DoctorShareStatementRefOut(Schema):
    id: int
    number: str | None
    period_start: date


class DoctorShareCenterOut(Schema):
    name_ar: str
    name_en: str
    address: str
    phone: str
    registration_no: str


class DoctorShareStatementDetailOut(DoctorShareStatementOut):
    doctor: DoctorShareDoctorOut
    is_own: bool = Field(..., description="The reader is the doctor: they never approve it.")
    month_over: bool
    previous: DoctorShareStatementRefOut | None
    by_service: list[DoctorShareByServiceOut]
    changes: DoctorShareChangesOut
    prepared_by: DoctorShareUserOut
    approved_by: DoctorShareUserOut | None
    center: DoctorShareCenterOut


class DoctorShareLineOut(DoctorShareTermsOut):
    id: int
    line_no: int
    performed_on: date
    patient: DoctorSharePatientOut
    invoice_number: str
    service: DoctorShareServiceOut
    units: int
    net_amount: DoctorShareMoney
    base_amount: DoctorShareMoney
    share_total: DoctorShareMoney
    share_before: DoctorShareMoney
    share: DoctorShareMoney
    original_statement: str | None = Field(
        ..., description="The statement this line changes, when it is not a new earning."
    )


# --- who performed ---------------------------------------------------------------------------


class DoctorShareUnassignedOut(Schema):
    id: int
    service: DoctorShareServiceOut
    quantity: int
    performed_at: datetime
    performed_by: DoctorShareUserOut | None
    ordered_by: DoctorShareUserOut | None = Field(
        ..., description="Who asked for it: a hint, never the answer."
    )
    visit_number: str
    patient: DoctorSharePatientOut


class DoctorSharePerformerIn(Schema):
    line_ids: list[int] = Field(..., min_length=1, max_length=500)
    doctor_id: int | None = Field(..., description="Null: no doctor performed them.")
    note: str = Field("", max_length=300)


class DoctorSharePerformerOut(Schema):
    recorded: int
