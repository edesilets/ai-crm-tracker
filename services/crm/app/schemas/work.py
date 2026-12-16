from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ..models.enums import BillingUnit, JobStatus, JobType, SoilType, WallMaterial
from .common import (
    Depth,
    Money,
    OptStr200,
    ORMModel,
    PatchModel,
    Quantity,
    Str200,
)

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


# ---------- type-specific job details ----------
# Every field is optional: crews fill them in as the work goes. On PATCH, only
# the fields sent are changed.

Feet = Annotated[Decimal, Field(ge=0, max_digits=7, decimal_places=2)]
Count = Annotated[int, Field(ge=0)]


class SnowDetailsIn(BaseModel):
    snow_event_id: int | None = Field(default=None, description="The storm")
    measured_depth_in: Depth | None = Field(
        default=None, description="Snow depth measured on site; used for pricing"
    )
    visit_number: Annotated[int | None, Field(default=None, ge=1)] = None
    salt_lbs: Annotated[
        Decimal | None, Field(default=None, ge=0, max_digits=8, decimal_places=2)
    ] = None
    ice_present: bool | None = None


class SnowDetailsOut(ORMModel):
    snow_event_id: int | None
    measured_depth_in: Decimal | None
    visit_number: int | None
    salt_lbs: Decimal | None
    ice_present: bool | None


class ExcavationDetailsIn(BaseModel):
    purpose: OptStr200 = None
    dig_safe_ticket: Annotated[str | None, Field(default=None, max_length=50)] = None
    length_ft: Feet | None = None
    width_ft: Feet | None = None
    depth_ft: Feet | None = None
    volume_cu_yd: Annotated[
        Decimal | None, Field(default=None, ge=0, max_digits=8, decimal_places=2)
    ] = None
    soil_type: SoilType | None = None
    haul_off_loads: Count | None = None


class ExcavationDetailsOut(ORMModel):
    purpose: str | None
    dig_safe_ticket: str | None
    length_ft: Decimal | None
    width_ft: Decimal | None
    depth_ft: Decimal | None
    volume_cu_yd: Decimal | None
    soil_type: SoilType | None
    haul_off_loads: int | None


class RetainingWallDetailsIn(BaseModel):
    length_ft: Feet | None = None
    height_ft: Feet | None = Field(default=None, description="Tallest exposed point")
    material: WallMaterial | None = None
    block_product: OptStr200 = Field(default=None, description="Make, style, color")
    block_count: Count | None = None
    has_cap: bool | None = None
    has_drain_pipe: bool | None = None
    geogrid_layers: Count | None = None
    engineered: bool | None = Field(default=None, description="Has a stamped design")


class RetainingWallDetailsOut(ORMModel):
    length_ft: Decimal | None
    height_ft: Decimal | None
    material: WallMaterial | None
    block_product: str | None
    block_count: int | None
    has_cap: bool | None
    has_drain_pipe: bool | None
    geogrid_layers: int | None
    engineered: bool | None


# The job types that have a details object, and the field that holds it.
DETAIL_FIELDS: dict[JobType, str] = {
    JobType.snow: "snow",
    JobType.excavation: "excavation",
    JobType.retaining_wall: "retaining_wall",
}


def check_details_match_type(data: BaseModel, job_type: JobType | None) -> None:
    """Only the details object for the job's own type may be sent."""
    for t, field in DETAIL_FIELDS.items():
        if getattr(data, field, None) is not None and t != job_type:
            raise ValueError(
                f"'{field}' details are only for {t.value} jobs"
                + (f", not {job_type.value}" if job_type else "")
            )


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
    job_type: JobType
    property_id: int
    agreement_id: int | None = Field(
        default=None,
        description="Default: the property's active agreement, if it has exactly one",
    )
    scheduled_at: AwareDatetime | None = None
    work_notes: str | None = None
    internal_notes: str | None = None
    snow: SnowDetailsIn | None = Field(default=None, description="Snow jobs only")
    excavation: ExcavationDetailsIn | None = Field(
        default=None, description="Excavation jobs only"
    )
    retaining_wall: RetainingWallDetailsIn | None = Field(
        default=None, description="Retaining wall jobs only"
    )
    items: list[JobItemIn] = []

    @model_validator(mode="after")
    def _details(self):
        check_details_match_type(self, self.job_type)
        return self


class JobUpdate(PatchModel):
    """Changing job_type drops the details of the old type."""

    NOT_NULL = ("job_type",)

    job_type: JobType | None = None
    agreement_id: int | None = None
    scheduled_at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    work_notes: str | None = None
    internal_notes: str | None = None
    snow: SnowDetailsIn | None = None
    excavation: ExcavationDetailsIn | None = None
    retaining_wall: RetainingWallDetailsIn | None = None


class JobComplete(BaseModel):
    completed_at: AwareDatetime | None = Field(default=None, description="Default: now")
    measured_depth_in: Depth | None = Field(
        default=None, description="Snow jobs only: depth measured on site"
    )
    work_notes: str | None = None


class JobOut(ORMModel):
    id: int
    job_type: JobType
    property_id: int
    customer_id: int
    agreement_id: int | None
    status: JobStatus
    scheduled_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    snow: SnowDetailsOut | None = Field(description="Set on snow jobs only")
    excavation: ExcavationDetailsOut | None = Field(
        description="Set on excavation jobs only"
    )
    retaining_wall: RetainingWallDetailsOut | None = Field(
        description="Set on retaining wall jobs only"
    )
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
    job_type: JobType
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
