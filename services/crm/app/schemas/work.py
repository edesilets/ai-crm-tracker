from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ..models.enums import BillingUnit, JobStatus
from .common import Depth, Money, ORMModel, PatchModel, Quantity, Str200

# ---------- snow events ----------


class SnowEventCreate(BaseModel):
    name: Str200
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    snowfall_in: Depth | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _dates(self):
        if self.ended_at and self.ended_at < self.started_at:
            raise ValueError("ended_at must be after started_at")
        return self


class SnowEventUpdate(PatchModel):
    NOT_NULL = ("name", "started_at")

    name: Str200 | None = None
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    snowfall_in: Depth | None = None
    notes: str | None = None


class SnowEventOut(ORMModel):
    id: int
    name: str
    started_at: datetime
    ended_at: datetime | None
    snowfall_in: Decimal | None
    notes: str | None
    created_at: datetime


class ScheduleEventJobs(BaseModel):
    """Create jobs for several properties during one snow event."""

    property_ids: Annotated[list[int], Field(min_length=1)]
    scheduled_at: AwareDatetime | None = None


# ---------- jobs ----------


class JobItemIn(BaseModel):
    service_id: int
    description: Annotated[str | None, Field(default=None, max_length=500)]
    billing_unit: BillingUnit | None = None
    quantity: Quantity = Decimal("1")
    unit_price: Money | None = Field(
        default=None,
        description="Leave empty to price from the job's agreement "
        "(using the job's measured depth, or the snow event's snowfall).",
    )


class JobItemOut(ORMModel):
    id: int
    service_id: int
    description: str
    billing_unit: BillingUnit
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    pricing_note: str | None


class CallbackCreate(BaseModel):
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    scheduled_for: AwareDatetime | None = None
    notes: str | None = None


class CallbackUpdate(PatchModel):
    NOT_NULL = ("reason",)

    reason: Annotated[str | None, Field(default=None, min_length=1, max_length=500)]
    scheduled_for: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    notes: str | None = None


class CallbackOut(ORMModel):
    id: int
    job_id: int
    reason: str
    scheduled_for: datetime | None
    completed_at: datetime | None
    notes: str | None
    created_at: datetime


class JobCreate(BaseModel):
    property_id: int
    agreement_id: int | None = Field(
        default=None,
        description="Default: the property's active agreement, if it has exactly one",
    )
    snow_event_id: int | None = None
    scheduled_at: AwareDatetime | None = None
    measured_depth_in: Depth | None = None
    work_notes: str | None = None
    internal_notes: str | None = None
    items: list[JobItemIn] = []


class JobUpdate(PatchModel):
    agreement_id: int | None = None
    snow_event_id: int | None = None
    scheduled_at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    measured_depth_in: Depth | None = None
    work_notes: str | None = None
    internal_notes: str | None = None


class JobComplete(BaseModel):
    completed_at: AwareDatetime | None = Field(default=None, description="Default: now")
    measured_depth_in: Depth | None = None
    work_notes: str | None = None


class JobOut(ORMModel):
    id: int
    property_id: int
    customer_id: int
    agreement_id: int | None
    snow_event_id: int | None
    status: JobStatus
    scheduled_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    measured_depth_in: Decimal | None
    work_notes: str | None
    internal_notes: str | None
    items: list[JobItemOut]
    total: Decimal
    callbacks: list[CallbackOut]
    open_callback_count: int
    created_at: datetime
    updated_at: datetime


class JobSiteOut(BaseModel):
    """Where a job is, for the tracking app."""

    job_id: int
    status: JobStatus
    customer_id: int
    property_id: int
    street: str
    street2: str | None
    city: str
    state: str
    postal_code: str
    latitude: float | None
    longitude: float | None
