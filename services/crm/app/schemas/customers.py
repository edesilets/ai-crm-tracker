from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ..models.enums import (
    ActivityType,
    BillingTerms,
    ContactKind,
    ContactMethod,
    CustomerStatus,
    CustomerType,
    LeadSource,
)
from .common import (
    OptStr20,
    OptStr100,
    OptStr200,
    OptStr255,
    ORMModel,
    PatchModel,
    Str100,
)

# ---------- contacts ----------


class ContactCreate(BaseModel):
    kind: ContactKind
    value: Annotated[str, Field(min_length=1, max_length=255)]
    label: Annotated[str | None, Field(default=None, max_length=50)]
    is_primary: bool = False


class ContactUpdate(PatchModel):
    NOT_NULL = ("kind", "value", "is_primary")

    kind: ContactKind | None = None
    value: Annotated[str | None, Field(default=None, min_length=1, max_length=255)]
    label: Annotated[str | None, Field(default=None, max_length=50)]
    is_primary: bool | None = None


class ContactOut(ORMModel):
    id: int
    customer_id: int
    kind: ContactKind
    value: str
    label: str | None
    is_primary: bool


# ---------- customers ----------


class CustomerFields(BaseModel):
    first_name: Str100
    last_name: Str100
    company_name: OptStr200 = None
    customer_type: CustomerType = CustomerType.residential
    status: CustomerStatus = CustomerStatus.lead
    preferred_contact_method: ContactMethod | None = None
    lead_source: LeadSource | None = None
    lead_source_detail: OptStr200 = None
    first_contacted_on: date | None = None
    follow_up_on: date | None = None
    billing_street: OptStr255 = None
    billing_street2: OptStr255 = None
    billing_city: OptStr100 = None
    billing_state: OptStr100 = None
    billing_postal_code: OptStr20 = None
    billing_terms: BillingTerms = BillingTerms.due_on_receipt
    billing_terms_note: OptStr200 = None
    notes: str | None = None


class CustomerCreate(CustomerFields):
    phone: OptStr100 = Field(default=None, description="Saved as the primary phone")
    email: OptStr255 = Field(default=None, description="Saved as the primary email")
    contacts: list[ContactCreate] = Field(default=[], description="Other contacts")

    @model_validator(mode="after")
    def _one_primary_per_kind(self):
        kinds = [c.kind for c in self.contacts if c.is_primary]
        kinds += [ContactKind.phone] if self.phone else []
        kinds += [ContactKind.email] if self.email else []
        if len(kinds) != len(set(kinds)):
            raise ValueError("only one primary contact allowed per kind")
        return self


class CustomerUpdate(PatchModel):
    NOT_NULL = ("first_name", "last_name", "customer_type", "status", "billing_terms")

    first_name: Str100 | None = None
    last_name: Str100 | None = None
    company_name: OptStr200 = None
    customer_type: CustomerType | None = None
    status: CustomerStatus | None = None
    preferred_contact_method: ContactMethod | None = None
    lead_source: LeadSource | None = None
    lead_source_detail: OptStr200 = None
    first_contacted_on: date | None = None
    follow_up_on: date | None = None
    billing_street: OptStr255 = None
    billing_street2: OptStr255 = None
    billing_city: OptStr100 = None
    billing_state: OptStr100 = None
    billing_postal_code: OptStr20 = None
    billing_terms: BillingTerms | None = None
    billing_terms_note: OptStr200 = None
    notes: str | None = None


class CustomerOut(ORMModel, CustomerFields):
    id: int
    display_name: str
    primary_phone: str | None
    primary_email: str | None
    contacts: list[ContactOut]
    unpaid_balance: Decimal = Field(description="Balance on issued invoices")
    has_open_work: bool = Field(
        description="Money still owed, or a callback (return visit) outstanding"
    )
    created_at: datetime
    updated_at: datetime


class CustomerSummary(BaseModel):
    """Everything linked to a customer, with links to the full lists."""

    customer: CustomerOut
    counts: dict[str, int]
    quotes_by_status: dict[str, int]
    jobs_by_status: dict[str, int]
    total_invoiced: Decimal
    total_paid: Decimal
    unpaid_balance: Decimal
    last_activity_at: datetime | None
    links: dict[str, str]


# ---------- activities ----------


class ActivityCreate(BaseModel):
    customer_id: int
    property_id: int | None = None
    activity_type: ActivityType
    occurred_at: AwareDatetime | None = Field(default=None, description="Default: now")
    description: Annotated[str, Field(min_length=1)]
    follow_up_on: date | None = None


class ActivityUpdate(PatchModel):
    NOT_NULL = ("activity_type", "occurred_at", "description")

    property_id: int | None = None
    activity_type: ActivityType | None = None
    occurred_at: AwareDatetime | None = None
    description: Annotated[str | None, Field(default=None, min_length=1)]
    follow_up_on: date | None = None


class ActivityOut(ORMModel):
    id: int
    customer_id: int
    property_id: int | None
    activity_type: ActivityType
    occurred_at: datetime
    description: str
    follow_up_on: date | None
    created_by_id: int | None
    created_at: datetime
