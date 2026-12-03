from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from ..models.enums import InvoiceStatus, PaymentMethod
from .common import Money, OptStr100, ORMModel, Quantity

PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class InvoiceItemIn(BaseModel):
    service_id: int | None = None
    description: Annotated[str, Field(min_length=1, max_length=500)]
    quantity: Quantity = Decimal("1")
    unit_price: Money


class InvoiceItemOut(ORMModel):
    id: int
    job_id: int | None
    job_item_id: int | None
    service_id: int | None
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


class InvoiceCreate(BaseModel):
    customer_id: int
    property_id: int | None = None
    job_ids: list[int] = Field(
        default=[], description="Completed jobs to bill (their uninvoiced items)"
    )
    items: list[InvoiceItemIn] = Field(default=[], description="Extra charges")
    due_on: date | None = None
    notes: str | None = None


class InvoiceUpdate(BaseModel):
    property_id: int | None = None
    due_on: date | None = None
    notes: str | None = None


class InvoiceAddJobs(BaseModel):
    job_ids: Annotated[list[int], Field(min_length=1)]


class InvoiceIssue(BaseModel):
    issued_on: date | None = Field(default=None, description="Default: today")
    due_on: date | None = Field(
        default=None, description="Default: from the customer's billing terms"
    )


class PaymentCreate(BaseModel):
    amount: PositiveMoney
    method: PaymentMethod
    received_on: date | None = Field(default=None, description="Default: today")
    reference: OptStr100 = Field(default=None, description="Check or transaction no.")
    notes: str | None = None


class PaymentOut(ORMModel):
    id: int
    invoice_id: int
    customer_id: int
    amount: Decimal
    method: PaymentMethod
    received_on: date
    reference: str | None
    notes: str | None
    created_at: datetime


class InvoiceOut(ORMModel):
    id: int
    invoice_number: str
    customer_id: int
    property_id: int | None
    status: InvoiceStatus
    issued_on: date | None
    due_on: date | None
    voided_at: datetime | None
    notes: str | None
    items: list[InvoiceItemOut]
    total: Decimal
    amount_paid: Decimal
    balance_due: Decimal
    payments: list[PaymentOut]
    created_at: datetime
    updated_at: datetime
