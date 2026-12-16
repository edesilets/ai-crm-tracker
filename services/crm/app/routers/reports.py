"""Dashboard numbers and business reports."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session, selectinload

from ..db import get_db, today
from ..models import (
    Activity,
    Customer,
    CustomerStatus,
    Invoice,
    InvoiceState,
    Job,
    JobCallback,
    JobItem,
    JobStatus,
    JobType,
    Payment,
    Property,
    PropertyStatus,
    Quote,
    QuoteItem,
    QuoteStatus,
)
from ..models.computed import invoice_paid, invoice_total
from .common import day_end, day_start

router = APIRouter(tags=["dashboard & reports"])

ZERO = Decimal("0.00")


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _period(since: date | None, until: date | None):
    """Filter helpers for a date column and a timestamp column."""

    def on_date(col):
        conds = []
        if since:
            conds.append(col >= since)
        if until:
            conds.append(col <= until)
        return and_(true(), *conds)

    def at_time(col):
        conds = []
        if since:
            conds.append(col >= day_start(since))
        if until:
            conds.append(col < day_end(until))
        return and_(true(), *conds)

    return on_date, at_time


# ---------- dashboard ----------


class Dashboard(BaseModel):
    period_since: date | None
    period_until: date | None
    customers_total: int
    customers_by_status: dict[str, int]
    active_customers: int
    customers_with_open_work: int
    new_leads: int
    outstanding_quotes: int
    outstanding_quotes_value: Decimal
    active_properties: int
    jobs_scheduled: int
    jobs_in_progress: int
    jobs_completed: int
    total_job_value: Decimal
    payments_received: Decimal
    outstanding_balance: Decimal
    overdue_balance: Decimal
    overdue_invoices: int
    open_callbacks: int
    follow_ups_due: int


@router.get("/dashboard", response_model=Dashboard)
def dashboard(
    since: date | None = Query(None, description="Period start (default: all time)"),
    until: date | None = Query(None, description="Period end (default: today)"),
    new_lead_days: int = Query(30, ge=1, description="How recent a 'new' lead is"),
    db: Session = Depends(get_db),
):
    """At-a-glance numbers. Job, payment totals use the period; the rest are current."""
    on_date, at_time = _period(since, until)
    now = today()

    def scalar(stmt):
        return db.scalar(stmt) or 0

    by_status = dict(
        db.execute(
            select(Customer.status, func.count()).group_by(Customer.status)
        ).all()
    )
    outstanding = and_(
        Quote.status == QuoteStatus.sent,
        or_(Quote.expires_on.is_(None), Quote.expires_on >= now),
    )
    issued = Invoice.state == InvoiceState.issued
    balance = invoice_total - invoice_paid
    overdue = and_(issued, Invoice.due_on < now, balance > 0)

    return Dashboard(
        period_since=since,
        period_until=until,
        customers_total=sum(by_status.values()),
        customers_by_status={str(k): v for k, v in by_status.items()},
        active_customers=by_status.get(CustomerStatus.active, 0),
        customers_with_open_work=scalar(
            select(func.count()).select_from(Customer).where(Customer.has_open_work)
        ),
        new_leads=scalar(
            select(func.count())
            .select_from(Customer)
            .where(
                Customer.status == CustomerStatus.lead,
                Customer.created_at >= day_start(now - timedelta(days=new_lead_days)),
            )
        ),
        outstanding_quotes=scalar(
            select(func.count()).select_from(Quote).where(outstanding)
        ),
        outstanding_quotes_value=_money(
            scalar(
                select(func.sum(QuoteItem.line_total)).join(Quote).where(outstanding)
            )
        ),
        active_properties=scalar(
            select(func.count())
            .select_from(Property)
            .where(Property.status == PropertyStatus.active)
        ),
        jobs_scheduled=scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == JobStatus.scheduled)
        ),
        jobs_in_progress=scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == JobStatus.in_progress)
        ),
        jobs_completed=scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == JobStatus.completed, at_time(Job.completed_at))
        ),
        total_job_value=_money(
            scalar(
                select(func.sum(JobItem.line_total))
                .join(Job)
                .where(Job.status == JobStatus.completed, at_time(Job.completed_at))
            )
        ),
        payments_received=_money(
            scalar(select(func.sum(Payment.amount)).where(on_date(Payment.received_on)))
        ),
        outstanding_balance=_money(
            scalar(select(func.sum(balance)).select_from(Invoice).where(issued))
        ),
        overdue_balance=_money(
            scalar(select(func.sum(balance)).select_from(Invoice).where(overdue))
        ),
        overdue_invoices=scalar(
            select(func.count()).select_from(Invoice).where(overdue)
        ),
        open_callbacks=scalar(
            select(func.count())
            .select_from(JobCallback)
            .where(JobCallback.completed_at.is_(None))
        ),
        follow_ups_due=scalar(
            select(func.count())
            .select_from(Customer)
            .where(Customer.follow_up_on <= now)
        )
        + scalar(
            select(func.count())
            .select_from(Activity)
            .where(Activity.follow_up_on <= now)
        ),
    )


# ---------- revenue ----------


class RevenueRow(BaseModel):
    id: int | None
    name: str
    invoice_count: int
    invoiced: Decimal
    paid: Decimal
    balance: Decimal


@router.get("/reports/revenue", response_model=list[RevenueRow])
def revenue(
    group_by: Literal["customer", "property"] = "customer",
    since: date | None = Query(None, description="Invoices issued on/after"),
    until: date | None = Query(None, description="Invoices issued on/before"),
    db: Session = Depends(get_db),
):
    """Invoiced amounts (issued invoices) and what has been paid on them."""
    on_date, _ = _period(since, until)
    key = Invoice.customer_id if group_by == "customer" else Invoice.property_id
    rows = db.execute(
        select(
            key,
            func.count(),
            func.sum(invoice_total),
            func.sum(invoice_paid),
        )
        .where(Invoice.state == InvoiceState.issued, on_date(Invoice.issued_on))
        .group_by(key)
    ).all()

    if group_by == "customer":
        names = {
            c.id: c.display_name
            for c in db.scalars(
                select(Customer).where(Customer.id.in_([r[0] for r in rows]))
            )
        }
    else:
        names = {
            p.id: f"{p.name} - {p.street}, {p.city}"
            for p in db.scalars(
                select(Property).where(Property.id.in_([r[0] for r in rows]))
            )
        }
    result = [
        RevenueRow(
            id=r[0],
            name=names.get(r[0], "(no property)"),
            invoice_count=r[1],
            invoiced=_money(r[2]),
            paid=_money(r[3]),
            balance=_money((r[2] or 0) - (r[3] or 0)),
        )
        for r in rows
    ]
    return sorted(result, key=lambda r: r.invoiced, reverse=True)


class SeasonRow(BaseModel):
    season: str
    invoiced: Decimal
    payments_received: Decimal
    jobs_completed: int
    job_value: Decimal


@router.get("/reports/seasonal-revenue", response_model=list[SeasonRow])
def seasonal_revenue(
    season_start_month: int = Query(
        7, ge=1, le=12, description="Month a season starts (7 = July-June seasons)"
    ),
    db: Session = Depends(get_db),
):
    """Totals per season, e.g. "2025-26"."""

    def season_of(d: date) -> str:
        start_year = d.year if d.month >= season_start_month else d.year - 1
        if season_start_month == 1:
            return str(start_year)
        return f"{start_year}-{(start_year + 1) % 100:02d}"

    seasons: dict[str, dict] = {}

    def bucket(name: str) -> dict:
        return seasons.setdefault(
            name, {"invoiced": ZERO, "payments": ZERO, "jobs": 0, "job_value": ZERO}
        )

    month = func.date_trunc("month", Invoice.issued_on)
    for m, total in db.execute(
        select(month, func.sum(invoice_total))
        .where(Invoice.state == InvoiceState.issued)
        .group_by(month)
    ):
        bucket(season_of(m.date()))["invoiced"] += _money(total)

    month = func.date_trunc("month", Payment.received_on)
    for m, total in db.execute(select(month, func.sum(Payment.amount)).group_by(month)):
        bucket(season_of(m.date()))["payments"] += _money(total)

    local_done = func.timezone(func.current_setting("TimeZone"), Job.completed_at)
    month = func.date_trunc("month", local_done)
    job_value = (
        select(func.coalesce(func.sum(JobItem.line_total), 0))
        .where(JobItem.job_id == Job.id)
        .correlate(Job)
        .scalar_subquery()
    )
    for m, count, value in db.execute(
        select(month, func.count(), func.sum(job_value))
        .where(Job.status == JobStatus.completed)
        .group_by(month)
    ):
        b = bucket(season_of(m.date()))
        b["jobs"] += count
        b["job_value"] += _money(value)

    return [
        SeasonRow(
            season=name,
            invoiced=v["invoiced"],
            payments_received=v["payments"],
            jobs_completed=v["jobs"],
            job_value=v["job_value"],
        )
        for name, v in sorted(seasons.items(), reverse=True)
    ]


# ---------- invoices and payments ----------


class UnpaidInvoiceRow(BaseModel):
    invoice_id: int
    invoice_number: str
    customer_id: int
    customer_name: str
    issued_on: date
    due_on: date | None
    days_overdue: int
    status: str
    total: Decimal
    paid: Decimal
    balance: Decimal


@router.get("/reports/unpaid-invoices", response_model=list[UnpaidInvoiceRow])
def unpaid_invoices(customer_id: int | None = None, db: Session = Depends(get_db)):
    """Issued invoices with a balance, oldest due date first."""
    stmt = (
        select(Invoice, Customer)
        .join(Customer)
        .where(
            Invoice.state == InvoiceState.issued,
            invoice_total - invoice_paid > 0,
        )
        .order_by(Invoice.due_on.nulls_last(), Invoice.id)
    )
    if customer_id is not None:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    now = today()
    return [
        UnpaidInvoiceRow(
            invoice_id=inv.id,
            invoice_number=inv.invoice_number,
            customer_id=cust.id,
            customer_name=cust.display_name,
            issued_on=inv.issued_on,
            due_on=inv.due_on,
            days_overdue=max((now - inv.due_on).days, 0) if inv.due_on else 0,
            status=inv.status,
            total=inv.total,
            paid=inv.amount_paid,
            balance=inv.balance_due,
        )
        for inv, cust in db.execute(stmt)
    ]


class PaymentSummary(BaseModel):
    total: Decimal
    count: int
    by_method: dict[str, Decimal]
    by_month: dict[str, Decimal]


@router.get("/reports/payments", response_model=PaymentSummary)
def payment_summary(
    since: date | None = None,
    until: date | None = None,
    customer_id: int | None = None,
    db: Session = Depends(get_db),
):
    """Payment totals by method and month. GET /payments lists the payments."""
    on_date, _ = _period(since, until)
    where = [on_date(Payment.received_on)]
    if customer_id is not None:
        where.append(Payment.customer_id == customer_id)
    by_method = dict(
        db.execute(
            select(Payment.method, func.sum(Payment.amount))
            .where(*where)
            .group_by(Payment.method)
        ).all()
    )
    month = func.to_char(Payment.received_on, "YYYY-MM")
    by_month = dict(
        db.execute(
            select(month, func.sum(Payment.amount))
            .where(*where)
            .group_by(month)
            .order_by(month)
        ).all()
    )
    count = db.scalar(select(func.count()).select_from(Payment).where(*where))
    return PaymentSummary(
        total=_money(sum(by_method.values(), ZERO)),
        count=count or 0,
        by_method={str(k): _money(v) for k, v in by_method.items()},
        by_month={k: _money(v) for k, v in by_month.items()},
    )


# ---------- jobs ----------


class JobHistoryRow(BaseModel):
    job_id: int
    date: datetime | None
    status: str
    customer_id: int
    customer_name: str
    property_id: int
    property_name: str
    job_type: JobType
    snow_event_id: int | None
    measured_depth_in: Decimal | None
    total: Decimal


@router.get("/reports/jobs", response_model=list[JobHistoryRow])
def job_history(
    since: date | None = None,
    until: date | None = None,
    customer_id: int | None = None,
    property_id: int | None = None,
    status_: JobStatus | None = Query(None, alias="status"),
    job_type: JobType | None = None,
    db: Session = Depends(get_db),
):
    """Job history with customer and property names, newest first."""
    _, at_time = _period(since, until)
    job_time = func.coalesce(Job.completed_at, Job.scheduled_at)
    total = (
        select(func.coalesce(func.sum(JobItem.line_total), 0))
        .where(JobItem.job_id == Job.id)
        .correlate(Job)
        .scalar_subquery()
    )
    stmt = (
        select(Job, Property, Customer, total, job_time)
        .join(Property, Property.id == Job.property_id)
        .join(Customer, Customer.id == Property.customer_id)
        .where(at_time(job_time))
        .order_by(job_time.desc().nulls_last(), Job.id.desc())
        .options(selectinload(Job.snow))
    )
    if job_type is not None:
        stmt = stmt.where(Job.job_type == job_type)
    if customer_id is not None:
        stmt = stmt.where(Customer.id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Property.id == property_id)
    if status_ is not None:
        stmt = stmt.where(Job.status == status_)
    return [
        JobHistoryRow(
            job_id=job.id,
            date=when,
            status=job.status,
            customer_id=cust.id,
            customer_name=cust.display_name,
            property_id=prop.id,
            property_name=f"{prop.name} - {prop.street}",
            job_type=job.job_type,
            snow_event_id=job.snow_event_id,
            measured_depth_in=job.measured_depth_in,
            total=_money(value),
        )
        for job, prop, cust, value, when in db.execute(stmt)
    ]


# ---------- customer activity ----------


class CustomerActivityRow(BaseModel):
    customer_id: int
    customer_name: str
    activity_count: int
    by_type: dict[str, int]
    last_activity_at: datetime


@router.get("/reports/customer-activity", response_model=list[CustomerActivityRow])
def customer_activity(
    since: date | None = None,
    until: date | None = None,
    db: Session = Depends(get_db),
):
    """Who we've been in touch with, most recent first."""
    _, at_time = _period(since, until)
    rows = db.execute(
        select(
            Activity.customer_id,
            Activity.activity_type,
            func.count(),
            func.max(Activity.occurred_at),
        )
        .where(at_time(Activity.occurred_at))
        .group_by(Activity.customer_id, Activity.activity_type)
    ).all()
    per_customer: dict[int, dict] = {}
    for cid, kind, count, last in rows:
        entry = per_customer.setdefault(cid, {"by_type": {}, "count": 0, "last": last})
        entry["by_type"][str(kind)] = count
        entry["count"] += count
        entry["last"] = max(entry["last"], last)
    names = {
        c.id: c.display_name
        for c in db.scalars(select(Customer).where(Customer.id.in_(per_customer)))
    }
    result = [
        CustomerActivityRow(
            customer_id=cid,
            customer_name=names[cid],
            activity_count=v["count"],
            by_type=v["by_type"],
            last_activity_at=v["last"],
        )
        for cid, v in per_customer.items()
    ]
    return sorted(result, key=lambda r: r.last_activity_at, reverse=True)


# ---------- quotes ----------


class QuoteAcceptance(BaseModel):
    since: date | None
    until: date | None
    total: int
    by_status: dict[str, int]
    decided: int
    accepted: int
    acceptance_rate: float | None
    average_days_to_accept: float | None


@router.get("/reports/quote-acceptance", response_model=QuoteAcceptance)
def quote_acceptance(
    since: date | None = Query(None, description="Quotes issued on/after"),
    until: date | None = Query(None, description="Quotes issued on/before"),
    db: Session = Depends(get_db),
):
    """Acceptance rate = accepted / (accepted + declined + expired + withdrawn)."""
    on_date, _ = _period(since, until)
    by_status = {
        str(k): v
        for k, v in db.execute(
            select(Quote.status, func.count())
            .where(on_date(Quote.issued_on))
            .group_by(Quote.status)
        )
    }
    decided_statuses = ("accepted", "declined", "expired", "withdrawn")
    decided = sum(by_status.get(s, 0) for s in decided_statuses)
    accepted = by_status.get("accepted", 0)
    avg_days = db.scalar(
        select(func.avg(Quote.accepted_on - Quote.issued_on)).where(
            Quote.status == QuoteStatus.accepted, on_date(Quote.issued_on)
        )
    )
    return QuoteAcceptance(
        since=since,
        until=until,
        total=sum(by_status.values()),
        by_status=by_status,
        decided=decided,
        accepted=accepted,
        acceptance_rate=round(accepted / decided, 4) if decided else None,
        average_days_to_accept=round(float(avg_days), 1)
        if avg_days is not None
        else None,
    )
