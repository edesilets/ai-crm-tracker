from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import LOCAL_TIMEZONE
from ..db import get_db, today
from ..models import (
    BILLING_TERMS_DAYS,
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceState,
    InvoiceStatus,
    Job,
    JobStatus,
    Payment,
    PaymentMethod,
    Property,
)
from ..schemas.billing import (
    InvoiceAddJobs,
    InvoiceCreate,
    InvoiceIssue,
    InvoiceItemIn,
    InvoiceOut,
    InvoiceUpdate,
    PaymentCreate,
    PaymentOut,
)
from .common import (
    Limit,
    Offset,
    conflict,
    get_or_404,
    require_exists,
    unprocessable,
)
from .work import _invoiced, load_job

router = APIRouter()

UNPAID = (InvoiceStatus.issued, InvoiceStatus.partially_paid, InvoiceStatus.overdue)


def _invoice_query():
    return select(Invoice).options(
        selectinload(Invoice.items), selectinload(Invoice.payments)
    )


def load_invoice(db: Session, invoice_id: int) -> Invoice:
    invoice = db.scalar(
        _invoice_query()
        .where(Invoice.id == invoice_id)
        .execution_options(populate_existing=True)
    )
    if invoice is None:
        get_or_404(db, Invoice, invoice_id)
    return invoice


def _require_draft(invoice: Invoice) -> None:
    if invoice.state != InvoiceState.draft:
        raise conflict(
            f"Invoice {invoice.invoice_number} is {invoice.state}, not draft"
        )


def _check_property(db: Session, customer_id: int, property_id: int | None) -> None:
    if property_id is None:
        return
    prop = require_exists(db, Property, property_id, "Property")
    if prop.customer_id != customer_id:
        raise unprocessable("Property belongs to a different customer")


def _job_lines(db: Session, invoice: Invoice, job_ids: list[int]) -> list[InvoiceItem]:
    """Invoice lines for the uninvoiced services performed on completed jobs."""
    lines = []
    for job_id in job_ids:
        job = load_job(db, job_id) if db.get(Job, job_id) else None
        if job is None:
            raise unprocessable(f"Job {job_id} not found")
        if job.customer_id != invoice.customer_id:
            raise unprocessable(f"Job {job_id} is for a different customer")
        if invoice.property_id is not None and job.property_id != invoice.property_id:
            raise unprocessable(f"Job {job_id} is for a different property")
        if job.status != JobStatus.completed:
            raise unprocessable(f"Job {job_id} is {job.status}, not completed")
        pending = [i for i in job.items if not _invoiced(db, i.id)]
        already = {li.job_item_id for li in invoice.items}
        pending = [i for i in pending if i.id not in already]
        if not pending:
            raise unprocessable(f"Job {job_id} has nothing left to invoice")
        done = job.completed_at.astimezone(LOCAL_TIMEZONE).date()
        lines += [
            InvoiceItem(
                job_id=job.id,
                job_item_id=i.id,
                service_id=i.service_id,
                description=f"{done.isoformat()} {i.description}"[:500],
                quantity=i.quantity,
                unit_price=i.unit_price,
            )
            for i in pending
        ]
    return lines


def _manual_lines(items: list[InvoiceItemIn]) -> list[InvoiceItem]:
    return [InvoiceItem(**i.model_dump()) for i in items]


# ---------- invoices ----------


@router.get("/invoices", response_model=list[InvoiceOut], tags=["invoices"])
def list_invoices(
    customer_id: int | None = None,
    property_id: int | None = None,
    status_: InvoiceStatus | None = Query(None, alias="status"),
    unpaid: bool | None = Query(
        None, description="true: issued, partially paid or overdue"
    ),
    since: date | None = Query(None, description="Issued on/after"),
    until: date | None = Query(None, description="Issued on/before"),
    limit: Limit = 100,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = _invoice_query().order_by(Invoice.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Invoice.property_id == property_id)
    if status_ is not None:
        stmt = stmt.where(Invoice.status == status_.value)
    if unpaid is not None:
        is_unpaid = Invoice.status.in_([s.value for s in UNPAID])
        stmt = stmt.where(is_unpaid if unpaid else ~is_unpaid)
    if since:
        stmt = stmt.where(Invoice.issued_on >= since)
    if until:
        stmt = stmt.where(Invoice.issued_on <= until)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/invoices",
    response_model=InvoiceOut,
    status_code=status.HTTP_201_CREATED,
    tags=["invoices"],
)
def create_invoice(data: InvoiceCreate, db: Session = Depends(get_db)):
    """Create a draft invoice from completed jobs and/or extra charges."""
    require_exists(db, Customer, data.customer_id, "Customer")
    _check_property(db, data.customer_id, data.property_id)
    if len(set(data.job_ids)) != len(data.job_ids):
        raise unprocessable("job_ids has duplicates")
    invoice = Invoice(
        customer_id=data.customer_id,
        property_id=data.property_id,
        due_on=data.due_on,
        notes=data.notes,
    )
    invoice.items = _job_lines(db, invoice, data.job_ids) + _manual_lines(data.items)
    if invoice.property_id is None:
        # Bill to the jobs' property when they're all at the same one.
        job_props = {db.get(Job, job_id).property_id for job_id in data.job_ids}
        if len(job_props) == 1:
            invoice.property_id = job_props.pop()
    db.add(invoice)
    db.commit()
    return load_invoice(db, invoice.id)


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut, tags=["invoices"])
def get_invoice(invoice_id: int, db: Session = Depends(get_db)):
    return load_invoice(db, invoice_id)


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut, tags=["invoices"])
def update_invoice(invoice_id: int, data: InvoiceUpdate, db: Session = Depends(get_db)):
    """Notes can always change; property only on drafts; due date until void."""
    invoice = load_invoice(db, invoice_id)
    fields = data.model_fields_set
    if invoice.state == InvoiceState.void and fields - {"notes"}:
        raise conflict("Invoice is void")
    if "property_id" in fields:
        _require_draft(invoice)
        _check_property(db, invoice.customer_id, data.property_id)
        invoice.property_id = data.property_id
    if "due_on" in fields:
        if data.due_on and invoice.issued_on and data.due_on < invoice.issued_on:
            raise unprocessable("due_on must be on or after issued_on")
        invoice.due_on = data.due_on
    if "notes" in fields:
        invoice.notes = data.notes
    db.commit()
    return load_invoice(db, invoice_id)


@router.post(
    "/invoices/{invoice_id}/jobs", response_model=InvoiceOut, tags=["invoices"]
)
def add_jobs(invoice_id: int, data: InvoiceAddJobs, db: Session = Depends(get_db)):
    invoice = load_invoice(db, invoice_id)
    _require_draft(invoice)
    invoice.items += _job_lines(db, invoice, data.job_ids)
    db.commit()
    return load_invoice(db, invoice_id)


@router.post(
    "/invoices/{invoice_id}/items", response_model=InvoiceOut, tags=["invoices"]
)
def add_item(invoice_id: int, data: InvoiceItemIn, db: Session = Depends(get_db)):
    invoice = load_invoice(db, invoice_id)
    _require_draft(invoice)
    invoice.items += _manual_lines([data])
    db.commit()
    return load_invoice(db, invoice_id)


@router.delete(
    "/invoice-items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["invoices"],
)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = get_or_404(db, InvoiceItem, item_id, "Invoice item")
    _require_draft(db.get(Invoice, item.invoice_id))
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/invoices/{invoice_id}/issue", response_model=InvoiceOut, tags=["invoices"]
)
def issue_invoice(
    invoice_id: int, data: InvoiceIssue | None = None, db: Session = Depends(get_db)
):
    """Finalize a draft. The due date defaults from the customer's billing terms."""
    data = data or InvoiceIssue()
    invoice = load_invoice(db, invoice_id)
    _require_draft(invoice)
    if not invoice.items:
        raise unprocessable("Invoice has no items")
    issued = data.issued_on or today()
    terms = db.get(Customer, invoice.customer_id).billing_terms
    due = data.due_on or invoice.due_on or issued + timedelta(BILLING_TERMS_DAYS[terms])
    if due < issued:
        raise unprocessable("due_on must be on or after issued_on")
    invoice.state = InvoiceState.issued
    invoice.issued_on = issued
    invoice.due_on = due
    db.commit()
    return load_invoice(db, invoice_id)


@router.post(
    "/invoices/{invoice_id}/void", response_model=InvoiceOut, tags=["invoices"]
)
def void_invoice(invoice_id: int, db: Session = Depends(get_db)):
    """Cancel an invoice. Its jobs can then be invoiced again."""
    invoice = load_invoice(db, invoice_id)
    if invoice.state == InvoiceState.void:
        raise conflict("Invoice is already void")
    if invoice.payments:
        raise conflict("Invoice has payments; delete them first")
    invoice.state = InvoiceState.void
    invoice.voided_at = datetime.now(UTC)
    db.commit()
    return load_invoice(db, invoice_id)


@router.delete(
    "/invoices/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["invoices"]
)
def delete_invoice(invoice_id: int, db: Session = Depends(get_db)):
    """Only drafts can be deleted; issued invoices are voided to keep the record."""
    invoice = load_invoice(db, invoice_id)
    _require_draft(invoice)
    db.delete(invoice)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- payments ----------


@router.post(
    "/invoices/{invoice_id}/payments",
    response_model=PaymentOut,
    status_code=status.HTTP_201_CREATED,
    tags=["payments"],
)
def add_payment(invoice_id: int, data: PaymentCreate, db: Session = Depends(get_db)):
    invoice = load_invoice(db, invoice_id)
    if invoice.state != InvoiceState.issued:
        raise conflict(f"Invoice is {invoice.state}; payments need an issued invoice")
    if data.amount > invoice.balance_due:
        raise unprocessable(
            f"Payment {data.amount} is more than the balance due {invoice.balance_due}"
        )
    payment = Payment(invoice_id=invoice.id, **data.model_dump(exclude_none=True))
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/payments", response_model=list[PaymentOut], tags=["payments"])
def list_payments(
    customer_id: int | None = None,
    invoice_id: int | None = None,
    method: PaymentMethod | None = None,
    since: date | None = Query(None, description="Received on/after"),
    until: date | None = Query(None, description="Received on/before"),
    limit: Limit = 200,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = select(Payment).order_by(Payment.received_on.desc(), Payment.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Payment.customer_id == customer_id)
    if invoice_id is not None:
        stmt = stmt.where(Payment.invoice_id == invoice_id)
    if method is not None:
        stmt = stmt.where(Payment.method == method)
    if since:
        stmt = stmt.where(Payment.received_on >= since)
    if until:
        stmt = stmt.where(Payment.received_on <= until)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.delete(
    "/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["payments"]
)
def delete_payment(payment_id: int, db: Session = Depends(get_db)):
    """Remove a payment entered by mistake."""
    db.delete(get_or_404(db, Payment, payment_id, "Payment"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
