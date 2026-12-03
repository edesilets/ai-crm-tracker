from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from ..models.enums import (
    AgreementStatus,
    BillingMethod,
    BillingUnit,
    QuoteStatus,
    ServiceCategory,
)
from .common import (
    Depth,
    Money,
    OptStr200,
    ORMModel,
    PatchModel,
    PricedLineIn,
    Quantity,
    Str100,
    Str200,
    TierOut,
)

OptDescription = Annotated[str | None, Field(default=None, max_length=500)]

# ---------- services ----------


class ServiceCreate(BaseModel):
    name: Str100
    category: ServiceCategory
    billing_unit: BillingUnit
    default_rate: Money | None = None
    description: str | None = None
    is_active: bool = True


class ServiceUpdate(PatchModel):
    NOT_NULL = ("name", "category", "billing_unit", "is_active")

    name: Str100 | None = None
    category: ServiceCategory | None = None
    billing_unit: BillingUnit | None = None
    default_rate: Money | None = None
    description: str | None = None
    is_active: bool | None = None


class ServiceOut(ORMModel):
    id: int
    name: str
    category: ServiceCategory
    billing_unit: BillingUnit
    default_rate: Decimal | None
    description: str | None
    is_active: bool


# ---------- quotes ----------


class QuoteItemIn(PricedLineIn):
    description: OptDescription = Field(
        default=None, description="Default: service name"
    )
    billing_unit: BillingUnit | None = Field(
        default=None, description="Default: the service's billing unit"
    )
    quantity: Quantity = Decimal("1")
    unit_price: Money | None = Field(
        default=None, description="Fixed price. Leave empty to price by snowfall tiers."
    )

    @model_validator(mode="after")
    def _rate_or_tiers(self):
        self._check_rate_or_tiers(self.unit_price)
        return self


class QuoteItemOut(ORMModel):
    id: int
    position: int
    service_id: int
    description: str
    billing_unit: BillingUnit
    quantity: Decimal
    unit_price: Decimal | None
    activation_depth_in: Decimal | None
    line_total: Decimal | None
    tiers: list[TierOut]


class QuoteCreate(BaseModel):
    property_id: int
    title: Str200
    issued_on: date | None = Field(default=None, description="Default: today")
    expires_on: date | None = None
    notes: str | None = None
    items: list[QuoteItemIn] = []


class QuoteUpdate(PatchModel):
    NOT_NULL = ("title", "status", "items", "issued_on")

    title: Str200 | None = None
    status: QuoteStatus | None = Field(
        default=None,
        description="draft, sent, declined, expired or withdrawn. "
        "Use POST /quotes/{id}/accept to accept.",
    )
    issued_on: date | None = None
    expires_on: date | None = None
    notes: str | None = None
    items: list[QuoteItemIn] | None = Field(
        default=None, description="Replaces all items (draft or sent quotes only)"
    )


class QuoteOut(ORMModel):
    id: int
    property_id: int
    customer_id: int
    title: str
    status: QuoteStatus
    issued_on: date
    expires_on: date | None
    sent_on: date | None
    accepted_on: date | None
    closed_on: date | None
    notes: str | None
    items: list[QuoteItemOut]
    fixed_total: Decimal = Field(
        description="Total of fixed-price items (snowfall-tiered items vary per storm)"
    )
    agreement_id: int | None
    created_at: datetime
    updated_at: datetime


class QuoteAccept(BaseModel):
    """Accepting a quote creates an agreement with copies of its prices."""

    accepted_on: date | None = Field(default=None, description="Default: today")
    agreement_name: OptStr200 = Field(default=None, description="Default: quote title")
    start_date: date | None = Field(default=None, description="Default: accepted_on")
    end_date: date | None = None
    activation_depth_in: Depth | None = None
    billing_method: BillingMethod = BillingMethod.per_visit
    special_terms: str | None = None
    instructions: str | None = None


# ---------- agreements ----------


class PriceIn(PricedLineIn):
    billing_unit: BillingUnit | None = Field(
        default=None, description="Default: the service's billing unit"
    )
    rate: Money | None = Field(
        default=None, description="Fixed rate. Leave empty to price by snowfall tiers."
    )
    effective_from: date | None = Field(
        default=None,
        description="Default: the agreement start date (new agreement) or today",
    )
    notes: str | None = None

    @model_validator(mode="after")
    def _rate_or_tiers(self):
        self._check_rate_or_tiers(self.rate)
        return self


class PriceOut(ORMModel):
    id: int
    service_id: int
    billing_unit: BillingUnit
    rate: Decimal | None
    activation_depth_in: Decimal | None
    effective_from: date
    effective_to: date | None
    notes: str | None
    tiers: list[TierOut]


class AgreementCreate(BaseModel):
    property_id: int
    name: Str200
    status: AgreementStatus = AgreementStatus.pending
    start_date: date
    end_date: date | None = None
    activation_depth_in: Depth | None = None
    billing_method: BillingMethod = BillingMethod.per_visit
    special_terms: str | None = None
    instructions: str | None = None
    prices: list[PriceIn] = []

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class AgreementUpdate(PatchModel):
    NOT_NULL = ("name", "status", "start_date", "billing_method")

    name: Str200 | None = None
    status: AgreementStatus | None = None
    start_date: date | None = None
    end_date: date | None = None
    activation_depth_in: Depth | None = None
    billing_method: BillingMethod | None = None
    special_terms: str | None = None
    instructions: str | None = None


class AgreementOut(ORMModel):
    id: int
    property_id: int
    customer_id: int
    quote_id: int | None
    name: str
    status: AgreementStatus
    start_date: date
    end_date: date | None
    activation_depth_in: Decimal | None
    billing_method: BillingMethod
    special_terms: str | None
    instructions: str | None
    current_prices: list[PriceOut] = Field(
        description="Prices in effect now or scheduled. "
        "See /agreements/{id}/prices?history=true for past prices."
    )
    created_at: datetime
    updated_at: datetime


class PriceQuote(BaseModel):
    """Result of looking up what a service costs under an agreement."""

    agreement_id: int
    service_id: int
    on: date
    depth_in: Decimal | None
    billing_unit: BillingUnit
    unit_price: Decimal
    note: str
