"""Service catalog, quotes, and agreements (the accepted, binding pricing)."""

import builtins
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base, TimestampMixin, enum_column, today
from .enums import (
    AgreementStatus,
    BillingMethod,
    BillingUnit,
    QuoteStatus,
    ServiceCategory,
)

if TYPE_CHECKING:
    from .properties import Property

DEPTH = Numeric(5, 2)  # inches of snow
MONEY = Numeric(12, 2)


def tier_checks() -> tuple[CheckConstraint, ...]:
    # A new set per table: a constraint object can only belong to one table.
    return (
        CheckConstraint("min_depth_in >= 0", name="min_depth_not_negative"),
        CheckConstraint(
            "max_depth_in IS NULL OR max_depth_in > min_depth_in",
            name="max_above_min",
        ),
        CheckConstraint("rate >= 0", name="rate_not_negative"),
    )


class Service(TimestampMixin, Base):
    """A service the business offers, with its default billing unit and rate."""

    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[ServiceCategory] = mapped_column(
        enum_column(ServiceCategory, "service_category"), index=True
    )
    billing_unit: Mapped[BillingUnit] = mapped_column(
        enum_column(BillingUnit, "billing_unit")
    )
    default_rate: Mapped[Decimal | None] = mapped_column(MONEY)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default=true(), default=True
    )


# ---------- quotes ----------


class Quote(TimestampMixin, Base):
    """A proposal for one property. Becomes an Agreement when accepted."""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[QuoteStatus] = mapped_column(
        enum_column(QuoteStatus, "quote_status"),
        server_default=QuoteStatus.draft.value,
        index=True,
    )
    issued_on: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    expires_on: Mapped[date | None] = mapped_column(Date)
    sent_on: Mapped[date | None] = mapped_column(Date)
    accepted_on: Mapped[date | None] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date)  # declined/expired/withdrawn
    notes: Mapped[str | None] = mapped_column(Text)

    property: Mapped["Property"] = relationship()
    items: Mapped[list["QuoteItem"]] = relationship(
        back_populates="quote",
        cascade="all, delete-orphan",
        order_by="QuoteItem.position",
    )

    if TYPE_CHECKING:
        customer_id: Mapped[int]  # calculated (computed.py)
        agreement_id: Mapped[int | None]

    @builtins.property
    def fixed_total(self) -> Decimal:
        """Total of items with a fixed price (snowfall-tiered items vary per storm)."""
        return sum(
            (i.line_total for i in self.items if i.line_total is not None),
            Decimal("0.00"),
        )


class QuoteItem(Base):
    __tablename__ = "quote_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "unit_price IS NULL OR unit_price >= 0", name="unit_price_not_negative"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(
        ForeignKey("quotes.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT")
    )
    description: Mapped[str] = mapped_column(String(500))
    billing_unit: Mapped[BillingUnit] = mapped_column(
        enum_column(BillingUnit, "billing_unit")
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default="1")
    # Null when the price depends on snowfall (see tiers).
    unit_price: Mapped[Decimal | None] = mapped_column(MONEY)
    activation_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    line_total: Mapped[Decimal | None] = mapped_column(
        MONEY, Computed("round(quantity * unit_price, 2)", persisted=True)
    )

    quote: Mapped[Quote] = relationship(back_populates="items")
    tiers: Mapped[list["QuoteItemTier"]] = relationship(
        cascade="all, delete-orphan", order_by="QuoteItemTier.min_depth_in"
    )


class QuoteItemTier(Base):
    """Snowfall pricing tier, e.g. 3-6 inches -> $100."""

    __tablename__ = "quote_item_tiers"
    __table_args__ = tier_checks()

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_item_id: Mapped[int] = mapped_column(
        ForeignKey("quote_items.id", ondelete="CASCADE"), index=True
    )
    min_depth_in: Mapped[Decimal] = mapped_column(DEPTH)
    max_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)  # null = no limit
    rate: Mapped[Decimal] = mapped_column(MONEY)


# ---------- agreements ----------


class Agreement(TimestampMixin, Base):
    """An accepted service agreement for one property.

    Its prices are copies, so later quotes never change them. Price changes add
    new AgreementPrice rows with effective dates; old rows are kept as history.
    """

    __tablename__ = "agreements"
    __table_args__ = (
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="end_after_start"
        ),
        CheckConstraint(
            "activation_depth_in IS NULL OR activation_depth_in >= 0",
            name="activation_depth_not_negative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    quote_id: Mapped[int | None] = mapped_column(
        ForeignKey("quotes.id", ondelete="RESTRICT"), unique=True
    )
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[AgreementStatus] = mapped_column(
        enum_column(AgreementStatus, "agreement_status"),
        server_default=AgreementStatus.pending.value,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    activation_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    billing_method: Mapped[BillingMethod] = mapped_column(
        enum_column(BillingMethod, "billing_method"),
        server_default=BillingMethod.per_visit.value,
    )
    special_terms: Mapped[str | None] = mapped_column(Text)
    instructions: Mapped[str | None] = mapped_column(Text)

    property: Mapped["Property"] = relationship(back_populates="agreements")
    prices: Mapped[list["AgreementPrice"]] = relationship(
        back_populates="agreement",
        order_by="(AgreementPrice.service_id, AgreementPrice.effective_from)",
    )

    if TYPE_CHECKING:
        customer_id: Mapped[int]  # calculated (computed.py)

    def covers(self, on: date) -> bool:
        return self.start_date <= on and (self.end_date is None or on <= self.end_date)

    @builtins.property
    def current_prices(self) -> list["AgreementPrice"]:
        """Prices in effect today or scheduled for later (not ended ones)."""
        now = today()
        return [
            p for p in self.prices if p.effective_to is None or p.effective_to >= now
        ]

    def price_for(self, service_id: int, on: date) -> "AgreementPrice | None":
        for p in self.prices:
            if p.service_id == service_id and p.in_effect(on):
                return p
        return None


class AgreementPrice(TimestampMixin, Base):
    """One service's price within an agreement, for a date range."""

    __tablename__ = "agreement_prices"
    __table_args__ = (
        CheckConstraint("rate IS NULL OR rate >= 0", name="rate_not_negative"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="effective_range",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agreement_id: Mapped[int] = mapped_column(
        ForeignKey("agreements.id", ondelete="RESTRICT"), index=True
    )
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT")
    )
    billing_unit: Mapped[BillingUnit] = mapped_column(
        enum_column(BillingUnit, "billing_unit")
    )
    # Fixed rate per billing unit; null when priced by snowfall tiers.
    rate: Mapped[Decimal | None] = mapped_column(MONEY)
    # Overrides the agreement's activation depth for this service.
    activation_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)  # null = still current
    notes: Mapped[str | None] = mapped_column(Text)

    agreement: Mapped[Agreement] = relationship(back_populates="prices")
    tiers: Mapped[list["AgreementPriceTier"]] = relationship(
        cascade="all, delete-orphan", order_by="AgreementPriceTier.min_depth_in"
    )

    def in_effect(self, on: date) -> bool:
        return self.effective_from <= on and (
            self.effective_to is None or on <= self.effective_to
        )


class AgreementPriceTier(Base):
    __tablename__ = "agreement_price_tiers"
    __table_args__ = tier_checks()

    id: Mapped[int] = mapped_column(primary_key=True)
    agreement_price_id: Mapped[int] = mapped_column(
        ForeignKey("agreement_prices.id", ondelete="CASCADE"), index=True
    )
    min_depth_in: Mapped[Decimal] = mapped_column(DEPTH)
    max_depth_in: Mapped[Decimal | None] = mapped_column(DEPTH)
    rate: Mapped[Decimal] = mapped_column(MONEY)
