"""Snow events and the jobs (site visits) done for them."""

import builtins
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base, TimestampMixin, enum_column
from .enums import BillingUnit, JobStatus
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

    jobs: Mapped[list["Job"]] = relationship(back_populates="snow_event")


class Job(TimestampMixin, Base):
    """One visit to a property to do work."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "measured_depth_in IS NULL OR measured_depth_in >= 0",
            name="depth_not_negative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    agreement_id: Mapped[int | None] = mapped_column(
        ForeignKey("agreements.id", ondelete="RESTRICT"), index=True
    )
    snow_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("snow_events.id", ondelete="RESTRICT"), index=True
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
    measured_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    work_notes: Mapped[str | None] = mapped_column(Text)  # what the crew did / saw
    internal_notes: Mapped[str | None] = mapped_column(Text)

    property: Mapped["Property"] = relationship()
    agreement: Mapped["Agreement | None"] = relationship()
    snow_event: Mapped[SnowEvent | None] = relationship(back_populates="jobs")
    items: Mapped[list["JobItem"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobItem.id"
    )
    callbacks: Mapped[list["JobCallback"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobCallback.id"
    )

    if TYPE_CHECKING:
        customer_id: Mapped[int]  # calculated (computed.py)

    @builtins.property
    def total(self) -> Decimal:
        return sum((i.line_total for i in self.items), Decimal("0.00"))

    @builtins.property
    def open_callback_count(self) -> int:
        return sum(1 for c in self.callbacks if c.completed_at is None)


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
