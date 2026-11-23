import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ColumnElement,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    and_,
    false,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from .db import Base, TimestampMixin

CENTS = Decimal("0.01")


class ContactKind(enum.StrEnum):
    phone = "phone"
    email = "email"
    other = "other"


class QuoteStatus(enum.StrEnum):
    draft = "draft"
    sent = "sent"
    accepted = "accepted"
    declined = "declined"
    expired = "expired"


class PaymentMethod(enum.StrEnum):
    cash = "cash"
    check = "check"
    card = "card"
    bank_transfer = "bank_transfer"
    other = "other"


def _enum_column(enum_cls: type[enum.Enum], name: str) -> Enum:
    # Stored as VARCHAR + CHECK constraint, which is easier to migrate
    # than a native Postgres enum.
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


class Customer(TimestampMixin, Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100), index=True)
    street: Mapped[str | None] = mapped_column(String(255))
    street2: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str] = mapped_column(String(2), server_default="US")

    contacts: Mapped[list["CustomerContact"]] = relationship(
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="CustomerContact.id",
    )
    quotes: Mapped[list["Quote"]] = relationship(back_populates="customer")
    jobs: Mapped[list["Job"]] = relationship(back_populates="customer")

    if TYPE_CHECKING:
        # Calculated: True while the customer has at least one open job.
        # Defined at the bottom of this module, after Job.
        is_active: Mapped[bool]


class CustomerContact(TimestampMixin, Base):
    __tablename__ = "customer_contacts"
    __table_args__ = (
        # At most one primary phone / email / other per customer.
        Index(
            "uq_customer_contacts_primary_per_kind",
            "customer_id",
            "kind",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[ContactKind] = mapped_column(_enum_column(ContactKind, "contact_kind"))
    value: Mapped[str] = mapped_column(String(255))
    label: Mapped[str | None] = mapped_column(String(50))
    is_primary: Mapped[bool] = mapped_column(
        Boolean, server_default=false(), default=False
    )

    customer: Mapped[Customer] = relationship(back_populates="contacts")


class Quote(TimestampMixin, Base):
    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[QuoteStatus] = mapped_column(
        _enum_column(QuoteStatus, "quote_status"),
        default=QuoteStatus.draft,
        server_default=QuoteStatus.draft.value,
        index=True,
    )
    # Job site address. Defaults to the customer's address when not given.
    site_street: Mapped[str | None] = mapped_column(String(255))
    site_street2: Mapped[str | None] = mapped_column(String(255))
    site_city: Mapped[str | None] = mapped_column(String(100))
    site_state: Mapped[str | None] = mapped_column(String(100))
    site_postal_code: Mapped[str | None] = mapped_column(String(20))
    valid_until: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    customer: Mapped[Customer] = relationship(back_populates="quotes")
    line_items: Mapped[list["QuoteLineItem"]] = relationship(
        back_populates="quote",
        cascade="all, delete-orphan",
        order_by="QuoteLineItem.position",
    )
    job: Mapped["Job | None"] = relationship(back_populates="quote")

    if TYPE_CHECKING:
        # Calculated: the job created when this quote was accepted, if any.
        job_id: Mapped[int | None]

    @property
    def total(self) -> Decimal:
        return sum((item.line_total for item in self.line_items), Decimal("0.00"))


class QuoteLineItem(Base):
    __tablename__ = "quote_line_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(
        ForeignKey("quotes.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    quote: Mapped[Quote] = relationship(back_populates="line_items")

    @property
    def line_total(self) -> Decimal:
        return (self.quantity * self.unit_price).quantize(CENTS)


class Job(TimestampMixin, Base):
    """Work for an accepted quote. Created automatically when a quote is accepted.

    A job is open until it is paid in full and has no outstanding callbacks
    (or it is cancelled).
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("amount_due >= 0", name="amount_due_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(
        ForeignKey("quotes.id", ondelete="RESTRICT"), unique=True
    )
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    # Copied from the quote total on acceptance; can be adjusted for change orders.
    amount_due: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    work_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)

    quote: Mapped[Quote] = relationship(back_populates="job")
    customer: Mapped[Customer] = relationship(back_populates="jobs")
    payments: Mapped[list["Payment"]] = relationship(
        back_populates="job", order_by="(Payment.received_on, Payment.id)"
    )
    callbacks: Mapped[list["JobCallback"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobCallback.id",
    )

    if TYPE_CHECKING:
        # Calculated columns, defined at the bottom of this module.
        # (Under TYPE_CHECKING so SQLAlchemy doesn't create real columns for them.)
        amount_paid: Mapped[Decimal]
        open_callback_count: Mapped[int]
        is_open: Mapped[bool]

    @property
    def balance_due(self) -> Decimal:
        return self.amount_due - self.amount_paid

    @property
    def payment_received(self) -> bool:
        return self.amount_paid >= self.amount_due


class Payment(TimestampMixin, Base):
    """Money received for a job. Deposits and partial payments are separate rows."""

    __tablename__ = "payments"
    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("jobs.id", ondelete="RESTRICT"), index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    received_on: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    method: Mapped[PaymentMethod] = mapped_column(
        _enum_column(PaymentMethod, "payment_method")
    )
    reference: Mapped[str | None] = mapped_column(String(100))  # check no., txn id
    notes: Mapped[str | None] = mapped_column(Text)

    job: Mapped[Job] = relationship(back_populates="payments")


class JobCallback(TimestampMixin, Base):
    """A required return visit to the job site.

    Outstanding until completed_at is set.
    """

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


# ---------- calculated columns ----------
# Computed in SQL on every read, so they are always current and can be filtered on.

_amount_paid = (
    select(func.coalesce(func.sum(Payment.amount), 0))
    .where(Payment.job_id == Job.id)
    .correlate_except(Payment)
    .scalar_subquery()
)
_open_callback_count = (
    select(func.count(JobCallback.id))
    .where(JobCallback.job_id == Job.id, JobCallback.completed_at.is_(None))
    .correlate_except(JobCallback)
    .scalar_subquery()
)


def job_is_open() -> ColumnElement[bool]:
    """Not cancelled, and either not fully paid or waiting on a callback."""
    return and_(
        Job.cancelled_at.is_(None),
        or_(_amount_paid < Job.amount_due, _open_callback_count > 0),
    )


Job.amount_paid = column_property(_amount_paid)
Job.open_callback_count = column_property(_open_callback_count)
Job.is_open = column_property(job_is_open())

Customer.is_active = column_property(
    select(Job.id)
    .where(Job.customer_id == Customer.id, job_is_open())
    .correlate_except(Job)
    .exists()
)

Quote.job_id = column_property(
    select(Job.id)
    .where(Job.quote_id == Quote.id)
    .correlate_except(Job)
    .scalar_subquery()
)
