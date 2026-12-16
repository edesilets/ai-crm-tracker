"""All CRM tables. Import models from here so the calculated columns are attached."""

from . import computed  # noqa: F401  (attaches calculated columns)
from .billing import Invoice, InvoiceItem, Payment, invoice_number_seq
from .customers import Activity, Customer, CustomerContact
from .enums import *  # noqa: F403
from .pricing import (
    Agreement,
    AgreementPrice,
    AgreementPriceTier,
    Quote,
    QuoteItem,
    QuoteItemTier,
    Service,
)
from .properties import Property, PropertyPhoto
from .users import ApiToken, User
from .work import (
    Job,
    JobCallback,
    JobExcavationDetails,
    JobItem,
    JobRetainingWallDetails,
    JobSnowDetails,
    SnowEvent,
)

__all__ = [
    "Activity",
    "Agreement",
    "AgreementPrice",
    "AgreementPriceTier",
    "ApiToken",
    "Customer",
    "CustomerContact",
    "Invoice",
    "InvoiceItem",
    "Job",
    "JobCallback",
    "JobExcavationDetails",
    "JobItem",
    "JobRetainingWallDetails",
    "JobSnowDetails",
    "Payment",
    "Property",
    "PropertyPhoto",
    "Quote",
    "QuoteItem",
    "QuoteItemTier",
    "Service",
    "SnowEvent",
    "User",
    "invoice_number_seq",
]
