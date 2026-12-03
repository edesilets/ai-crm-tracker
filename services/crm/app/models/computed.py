"""Values calculated by the database on every read, so they are never stale.

Attached to the model classes after all of them are defined.
"""

from sqlalchemy import Numeric, case, cast, func, or_, select
from sqlalchemy.orm import column_property

from .billing import Invoice, InvoiceItem, Payment
from .customers import Customer
from .enums import InvoiceState, InvoiceStatus
from .pricing import Agreement, Quote
from .properties import Property
from .work import Job, JobCallback

# Typed so empty sums come back as 0.00, like the money columns.
ZERO = cast(0, Numeric(12, 2))

# ---------- invoices ----------

invoice_total = (
    select(func.coalesce(func.sum(InvoiceItem.line_total), ZERO))
    .where(InvoiceItem.invoice_id == Invoice.id)
    .correlate_except(InvoiceItem)
    .scalar_subquery()
)
invoice_paid = (
    select(func.coalesce(func.sum(Payment.amount), ZERO))
    .where(Payment.invoice_id == Invoice.id)
    .correlate_except(Payment)
    .scalar_subquery()
)
invoice_status = case(
    (Invoice.state == InvoiceState.void, InvoiceStatus.void.value),
    (Invoice.state == InvoiceState.draft, InvoiceStatus.draft.value),
    (invoice_paid >= invoice_total, InvoiceStatus.paid.value),
    (Invoice.due_on < func.current_date(), InvoiceStatus.overdue.value),
    (invoice_paid > 0, InvoiceStatus.partially_paid.value),
    else_=InvoiceStatus.issued.value,
)

Invoice.total = column_property(invoice_total)
Invoice.amount_paid = column_property(invoice_paid)
Invoice.status = column_property(invoice_status)

Payment.customer_id = column_property(
    select(Invoice.customer_id)
    .where(Invoice.id == Payment.invoice_id)
    .correlate_except(Invoice)
    .scalar_subquery()
)

# ---------- customer of property-based records ----------


def _customer_of(model):
    return column_property(
        select(Property.customer_id)
        .where(Property.id == model.property_id)
        .correlate_except(Property)
        .scalar_subquery()
    )


Quote.customer_id = _customer_of(Quote)
Agreement.customer_id = _customer_of(Agreement)
Job.customer_id = _customer_of(Job)

Quote.agreement_id = column_property(
    select(Agreement.id)
    .where(Agreement.quote_id == Quote.id)
    .correlate_except(Agreement)
    .scalar_subquery()
)

# ---------- customers ----------

# Sum of balances on issued (not draft, not void) invoices.
customer_unpaid_balance = (
    select(func.coalesce(func.sum(invoice_total - invoice_paid), ZERO))
    .where(Invoice.customer_id == Customer.id, Invoice.state == InvoiceState.issued)
    .correlate_except(Invoice)
    .scalar_subquery()
)
customer_open_callbacks = (
    select(JobCallback.id)
    .join(Job, Job.id == JobCallback.job_id)
    .join(Property, Property.id == Job.property_id)
    .where(Property.customer_id == Customer.id, JobCallback.completed_at.is_(None))
    .correlate_except(JobCallback, Job, Property)
    .exists()
)

Customer.unpaid_balance = column_property(customer_unpaid_balance)
# Open work: money still owed, or a return visit still needed.
Customer.has_open_work = column_property(
    or_(customer_unpaid_balance > 0, customer_open_callbacks)
)
