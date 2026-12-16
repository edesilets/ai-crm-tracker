"""Jobs (site visits), their type-specific details, and snow events (storms).

Every job has a type. Snow, excavation and retaining wall jobs also have a
details row (one table per type, keyed by the job). The details row repeats the
job's type and points at (jobs.id, jobs.job_type), so the database refuses
details that don't match the job's type.
"""

import builtins
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base, TimestampMixin, enum_column
from .enums import BillingUnit, JobStatus, JobType, SoilType, WallMaterial
from .pricing import DEPTH, MONEY

if TYPE_CHECKING:
    from .pricing import Agreement, Service
    from .properties import Property


class SnowEvent(TimestampMixin, Base):
    """A storm. Many properties can be serviced during one event."""

    __tablename__ = "snow_events"
    __table_args__ = (
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="end_after_start"
        ),
        CheckConstraint(
            "snowfall_in IS NULL OR snowfall_in >= 0", name="snowfall_not_negative"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))  # e.g. "Jan 14-15 nor'easter"
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snowfall_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    notes: Mapped[str | None] = mapped_column(Text)

    job_details: Mapped[list["JobSnowDetails"]] = relationship(
        back_populates="snow_event"
    )


class Job(TimestampMixin, Base):
    """One visit to a property to do work."""

    __tablename__ = "jobs"
    __table_args__ = (
        # Target of the details tables' (job_id, job_type) foreign keys.
        UniqueConstraint("id", "job_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[JobType] = mapped_column(
        enum_column(JobType, "job_type"), index=True
    )
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    agreement_id: Mapped[int | None] = mapped_column(
        ForeignKey("agreements.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus, "job_status"),
        server_default=JobStatus.scheduled.value,
        index=True,
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    work_notes: Mapped[str | None] = mapped_column(Text)  # what the crew did / saw
    internal_notes: Mapped[str | None] = mapped_column(Text)

    property: Mapped["Property"] = relationship()
    agreement: Mapped["Agreement | None"] = relationship()
    snow: Mapped["JobSnowDetails | None"] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    excavation: Mapped["JobExcavationDetails | None"] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    retaining_wall: Mapped["JobRetainingWallDetails | None"] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    items: Mapped[list["JobItem"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobItem.id"
    )
    callbacks: Mapped[list["JobCallback"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobCallback.id"
    )

    if TYPE_CHECKING:
        customer_id: Mapped[int]  # calculated (computed.py)

    @builtins.property
    def snow_event_id(self) -> int | None:
        return self.snow.snow_event_id if self.snow else None

    @builtins.property
    def measured_depth_in(self) -> Decimal | None:
        return self.snow.measured_depth_in if self.snow else None

    @builtins.property
    def total(self) -> Decimal:
        return sum((i.line_total for i in self.items), Decimal("0.00"))

    @builtins.property
    def open_callback_count(self) -> int:
        return sum(1 for c in self.callbacks if c.completed_at is None)


# ---------- type-specific details ----------


def _details_table_args(job_type: JobType, *checks: CheckConstraint) -> tuple:
    return (
        CheckConstraint(f"job_type = '{job_type.value}'", name="job_type_matches"),
        ForeignKeyConstraint(
            ["job_id", "job_type"],
            ["jobs.id", "jobs.job_type"],
            ondelete="CASCADE",
        ),
        *checks,
    )


def _not_negative(*columns: str) -> tuple[CheckConstraint, ...]:
    return tuple(
        CheckConstraint(f"{c} IS NULL OR {c} >= 0", name=f"{c}_not_negative")
        for c in columns
    )


FEET = Numeric(7, 2)


class JobSnowDetails(Base):
    """Snow job: which storm, how deep it was on site, materials used."""

    __tablename__ = "job_snow_details"
    __table_args__ = _details_table_args(
        JobType.snow,
        *_not_negative("measured_depth_in", "salt_lbs"),
        CheckConstraint(
            "visit_number IS NULL OR visit_number >= 1", name="visit_number_positive"
        ),
    )

    job_id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[JobType] = mapped_column(
        enum_column(JobType, "job_type"), server_default=JobType.snow.value
    )
    snow_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("snow_events.id", ondelete="RESTRICT"), index=True
    )
    measured_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    # 1 for the first push of a storm, 2 for the cleanup, and so on.
    visit_number: Mapped[int | None] = mapped_column(Integer)
    salt_lbs: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    ice_present: Mapped[bool | None] = mapped_column(Boolean)

    job: Mapped[Job] = relationship(back_populates="snow")
    snow_event: Mapped[SnowEvent | None] = relationship(back_populates="job_details")


class JobExcavationDetails(Base):
    """Excavation job: Dig Safe ticket, dig size, soil, haul-off."""

    __tablename__ = "job_excavation_details"
    __table_args__ = _details_table_args(
        JobType.excavation,
        *_not_negative(
            "length_ft", "width_ft", "depth_ft", "volume_cu_yd", "haul_off_loads"
        ),
    )

    job_id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[JobType] = mapped_column(
        enum_column(JobType, "job_type"), server_default=JobType.excavation.value
    )
    purpose: Mapped[str | None] = mapped_column(String(200))  # e.g. "foundation"
    dig_safe_ticket: Mapped[str | None] = mapped_column(String(50))
    length_ft: Mapped[Decimal | None] = mapped_column(FEET)
    width_ft: Mapped[Decimal | None] = mapped_column(FEET)
    depth_ft: Mapped[Decimal | None] = mapped_column(FEET)
    volume_cu_yd: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    soil_type: Mapped[SoilType | None] = mapped_column(
        enum_column(SoilType, "soil_type")
    )
    haul_off_loads: Mapped[int | None] = mapped_column(Integer)

    job: Mapped[Job] = relationship(back_populates="excavation")


class JobRetainingWallDetails(Base):
    """Retaining wall job: size, material, block, drainage and reinforcement."""

    __tablename__ = "job_retaining_wall_details"
    __table_args__ = _details_table_args(
        JobType.retaining_wall,
        *_not_negative("length_ft", "height_ft", "block_count", "geogrid_layers"),
    )

    job_id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[JobType] = mapped_column(
        enum_column(JobType, "job_type"), server_default=JobType.retaining_wall.value
    )
    length_ft: Mapped[Decimal | None] = mapped_column(FEET)
    height_ft: Mapped[Decimal | None] = mapped_column(FEET)  # tallest exposed point
    material: Mapped[WallMaterial | None] = mapped_column(
        enum_column(WallMaterial, "wall_material")
    )
    block_product: Mapped[str | None] = mapped_column(String(200))  # make, color
    block_count: Mapped[int | None] = mapped_column(Integer)
    has_cap: Mapped[bool | None] = mapped_column(Boolean)
    has_drain_pipe: Mapped[bool | None] = mapped_column(Boolean)
    geogrid_layers: Mapped[int | None] = mapped_column(Integer)
    engineered: Mapped[bool | None] = mapped_column(Boolean)  # stamped design

    job: Mapped[Job] = relationship(back_populates="retaining_wall")


class JobItem(Base):
    """A service performed on a job, with its quantity and price."""

    __tablename__ = "job_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), index=True
    )
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT")
    )
    description: Mapped[str] = mapped_column(String(500))
    billing_unit: Mapped[BillingUnit] = mapped_column(
        enum_column(BillingUnit, "billing_unit")
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    line_total: Mapped[Decimal] = mapped_column(
        MONEY, Computed("round(quantity * unit_price, 2)", persisted=True)
    )
    # How the price was worked out, e.g. "Agreement 4: 6-9 in tier at 7.5 in".
    pricing_note: Mapped[str | None] = mapped_column(String(300))

    job: Mapped[Job] = relationship(back_populates="items")
    service: Mapped["Service"] = relationship()


class JobCallback(TimestampMixin, Base):
    """A required return visit. Outstanding until completed_at is set."""

    __tablename__ = "job_callbacks"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(String(500))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)

    job: Mapped[Job] = relationship(back_populates="callbacks")
