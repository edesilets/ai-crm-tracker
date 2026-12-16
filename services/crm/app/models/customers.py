from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base, TimestampMixin, enum_column
from .enums import (
    ActivityType,
    BillingTerms,
    ContactKind,
    ContactMethod,
    CustomerStatus,
    CustomerType,
    LeadSource,
)

if TYPE_CHECKING:
    from .billing import Invoice
    from .properties import Property
    from .users import User


class Customer(TimestampMixin, Base):
    """A customer account. Service locations are separate Property records.

    A customer can have no properties, one, or many. Customers are never deleted (a
    database trigger refuses it); set the status to inactive or lost instead.
    """

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100), index=True)
    company_name: Mapped[str | None] = mapped_column(String(200), index=True)
    customer_type: Mapped[CustomerType] = mapped_column(
        enum_column(CustomerType, "customer_type"),
        server_default=CustomerType.residential.value,
    )
    status: Mapped[CustomerStatus] = mapped_column(
        enum_column(CustomerStatus, "customer_status"),
        server_default=CustomerStatus.lead.value,
        index=True,
    )
    preferred_contact_method: Mapped[ContactMethod | None] = mapped_column(
        enum_column(ContactMethod, "preferred_contact_method")
    )
    lead_source: Mapped[LeadSource | None] = mapped_column(
        enum_column(LeadSource, "lead_source")
    )
    lead_source_detail: Mapped[str | None] = mapped_column(String(200))
    first_contacted_on: Mapped[date | None] = mapped_column(Date)
    follow_up_on: Mapped[date | None] = mapped_column(Date, index=True)

    billing_street: Mapped[str | None] = mapped_column(String(255))
    billing_street2: Mapped[str | None] = mapped_column(String(255))
    billing_city: Mapped[str | None] = mapped_column(String(100))
    billing_state: Mapped[str | None] = mapped_column(String(100))
    billing_postal_code: Mapped[str | None] = mapped_column(String(20))
    billing_terms: Mapped[BillingTerms] = mapped_column(
        enum_column(BillingTerms, "billing_terms"),
        server_default=BillingTerms.due_on_receipt.value,
    )
    billing_terms_note: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)

    contacts: Mapped[list["CustomerContact"]] = relationship(
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="CustomerContact.id",
    )
    properties: Mapped[list["Property"]] = relationship(back_populates="customer")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="customer")
    activities: Mapped[list["Activity"]] = relationship(back_populates="customer")

    if TYPE_CHECKING:
        # Calculated in SQL (see computed.py).
        unpaid_balance: Mapped[Decimal]
        has_open_work: Mapped[bool]

    def _primary(self, kind: ContactKind) -> str | None:
        for c in self.contacts:
            if c.kind == kind and c.is_primary:
                return c.value
        return None

    @property
    def primary_phone(self) -> str | None:
        return self._primary(ContactKind.phone)

    @property
    def primary_email(self) -> str | None:
        return self._primary(ContactKind.email)

    @property
    def display_name(self) -> str:
        name = f"{self.first_name} {self.last_name}"
        return f"{name} ({self.company_name})" if self.company_name else name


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
    kind: Mapped[ContactKind] = mapped_column(enum_column(ContactKind, "contact_kind"))
    value: Mapped[str] = mapped_column(String(255))
    label: Mapped[str | None] = mapped_column(String(50))
    is_primary: Mapped[bool] = mapped_column(
        Boolean, server_default=false(), default=False
    )

    customer: Mapped[Customer] = relationship(back_populates="contacts")


class Activity(TimestampMixin, Base):
    """One entry in a customer's communication and activity history."""

    __tablename__ = "activities"
    __table_args__ = (
        Index("ix_activities_customer_occurred", "customer_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE")
    )
    property_id: Mapped[int | None] = mapped_column(
        ForeignKey("properties.id", ondelete="SET NULL"), index=True
    )
    activity_type: Mapped[ActivityType] = mapped_column(
        enum_column(ActivityType, "activity_type")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    description: Mapped[str] = mapped_column(Text)
    follow_up_on: Mapped[date | None] = mapped_column(Date, index=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    customer: Mapped[Customer] = relationship(back_populates="activities")
    created_by: Mapped["User | None"] = relationship()
