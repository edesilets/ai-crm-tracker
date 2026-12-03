from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from ..db import get_db, today
from ..models import (
    Activity,
    Agreement,
    ContactKind,
    Customer,
    CustomerContact,
    CustomerStatus,
    CustomerType,
    Invoice,
    InvoiceState,
    Job,
    Payment,
    Property,
    PropertyPhoto,
    Quote,
    User,
)
from ..schemas.customers import (
    ActivityCreate,
    ActivityOut,
    ActivityUpdate,
    ContactCreate,
    ContactOut,
    ContactUpdate,
    CustomerCreate,
    CustomerOut,
    CustomerSummary,
    CustomerUpdate,
)
from ..security import current_user
from .common import (
    Limit,
    Offset,
    apply_patch,
    conflict,
    get_or_404,
    require_exists,
    unprocessable,
)

router = APIRouter(tags=["customers"])


def load_customer(db: Session, customer_id: int) -> Customer:
    customer = db.scalar(
        select(Customer)
        .where(Customer.id == customer_id)
        .options(selectinload(Customer.contacts))
        .execution_options(populate_existing=True)
    )
    if customer is None:
        get_or_404(db, Customer, customer_id)  # raises 404
    return customer


def _clear_primary(
    db: Session, customer_id: int, kind: ContactKind, except_id: int | None = None
) -> None:
    stmt = (
        update(CustomerContact)
        .where(
            CustomerContact.customer_id == customer_id,
            CustomerContact.kind == kind,
            CustomerContact.is_primary.is_(True),
        )
        .values(is_primary=False)
    )
    if except_id is not None:
        stmt = stmt.where(CustomerContact.id != except_id)
    db.execute(stmt)


def _search_clause(q: str):
    """Match name, company, email, phone (ignoring formatting) or an address."""
    pattern = f"%{q}%"
    contact_match = (
        select(CustomerContact.id)
        .where(CustomerContact.customer_id == Customer.id)
        .where(CustomerContact.value.ilike(pattern))
    )
    digits = "".join(ch for ch in q if ch.isdigit())
    if len(digits) >= 3:
        contact_match = (
            select(CustomerContact.id)
            .where(CustomerContact.customer_id == Customer.id)
            .where(
                or_(
                    CustomerContact.value.ilike(pattern),
                    func.regexp_replace(CustomerContact.value, r"\D", "", "g").contains(
                        digits
                    ),
                )
            )
        )
    address_match = (
        select(Property.id)
        .where(Property.customer_id == Customer.id)
        .where(
            or_(
                Property.street.ilike(pattern),
                Property.city.ilike(pattern),
                Property.postal_code.ilike(pattern),
                Property.name.ilike(pattern),
            )
        )
    )
    full_name = Customer.first_name + " " + Customer.last_name
    return or_(
        full_name.ilike(pattern),
        Customer.last_name.ilike(pattern),
        Customer.company_name.ilike(pattern),
        Customer.billing_city.ilike(pattern),
        Customer.billing_postal_code.ilike(pattern),
        exists(contact_match),
        exists(address_match),
    )


# ---------- customers ----------


@router.get("/customers", response_model=list[CustomerOut])
def list_customers(
    q: str | None = Query(
        None, description="Name, company, phone, email, street, city or ZIP"
    ),
    status_: CustomerStatus | None = Query(None, alias="status"),
    customer_type: CustomerType | None = None,
    has_open_work: bool | None = Query(
        None, description="Money owed or a callback outstanding"
    ),
    follow_up_due: bool | None = Query(
        None, description="true: follow-up date is today or earlier"
    ),
    limit: Limit = 50,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = (
        select(Customer)
        .options(selectinload(Customer.contacts))
        .order_by(Customer.last_name, Customer.first_name, Customer.id)
    )
    if q:
        stmt = stmt.where(_search_clause(q.strip()))
    if status_ is not None:
        stmt = stmt.where(Customer.status == status_)
    if customer_type is not None:
        stmt = stmt.where(Customer.customer_type == customer_type)
    if has_open_work is not None:
        stmt = stmt.where(
            Customer.has_open_work if has_open_work else ~Customer.has_open_work
        )
    if follow_up_due:
        stmt = stmt.where(Customer.follow_up_on <= today())
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/customers", response_model=CustomerOut, status_code=status.HTTP_201_CREATED
)
def create_customer(data: CustomerCreate, db: Session = Depends(get_db)):
    contacts = [CustomerContact(**c.model_dump()) for c in data.contacts]
    if data.phone:
        contacts.append(
            CustomerContact(kind=ContactKind.phone, value=data.phone, is_primary=True)
        )
    if data.email:
        contacts.append(
            CustomerContact(kind=ContactKind.email, value=data.email, is_primary=True)
        )
    customer = Customer(
        **data.model_dump(exclude={"contacts", "phone", "email"}), contacts=contacts
    )
    db.add(customer)
    db.commit()
    return load_customer(db, customer.id)


@router.get("/customers/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, db: Session = Depends(get_db)):
    return load_customer(db, customer_id)


@router.patch("/customers/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int, data: CustomerUpdate, db: Session = Depends(get_db)
):
    apply_patch(load_customer(db, customer_id), data)
    db.commit()
    return load_customer(db, customer_id)


@router.delete("/customers/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_customer(customer_id: int, db: Session = Depends(get_db)):
    """Only customers with no properties or invoices can be deleted.

    Otherwise set the status to inactive or lost, which keeps their history.
    """
    customer = load_customer(db, customer_id)
    has_records = db.scalar(
        select(
            exists().where(Property.customer_id == customer_id)
            | exists().where(Invoice.customer_id == customer_id)
        )
    )
    if has_records:
        raise conflict(
            "Customer has properties or invoices; set the status to inactive "
            "or lost instead"
        )
    db.execute(Activity.__table__.delete().where(Activity.customer_id == customer_id))
    db.delete(customer)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/customers/{customer_id}/summary", response_model=CustomerSummary)
def customer_summary(customer_id: int, db: Session = Depends(get_db)):
    """One-stop view of a customer and everything linked to them."""
    customer = load_customer(db, customer_id)
    prop_ids = select(Property.id).where(Property.customer_id == customer_id)

    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    def by_status(model) -> dict[str, int]:
        rows = db.execute(
            select(model.status, func.count())
            .where(model.property_id.in_(prop_ids))
            .group_by(model.status)
        )
        return {str(s): n for s, n in rows}

    issued = (Invoice.customer_id == customer_id, Invoice.state == InvoiceState.issued)
    total_invoiced = db.scalar(
        select(func.coalesce(func.sum(Invoice.total), 0)).where(*issued)
    )
    total_paid = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0))
        .join(Invoice)
        .where(Invoice.customer_id == customer_id)
    )
    base = f"/customers/{customer_id}"
    return CustomerSummary(
        customer=CustomerOut.model_validate(customer),
        counts={
            "properties": count(Property, Property.customer_id == customer_id),
            "quotes": count(Quote, Quote.property_id.in_(prop_ids)),
            "agreements": count(Agreement, Agreement.property_id.in_(prop_ids)),
            "jobs": count(Job, Job.property_id.in_(prop_ids)),
            "invoices": count(Invoice, Invoice.customer_id == customer_id),
            "payments": count(
                Payment,
                Payment.invoice_id.in_(
                    select(Invoice.id).where(Invoice.customer_id == customer_id)
                ),
            ),
            "photos": count(PropertyPhoto, PropertyPhoto.property_id.in_(prop_ids)),
            "activities": count(Activity, Activity.customer_id == customer_id),
        },
        quotes_by_status=by_status(Quote),
        jobs_by_status=by_status(Job),
        total_invoiced=Decimal(total_invoiced),
        total_paid=Decimal(total_paid),
        unpaid_balance=customer.unpaid_balance,
        last_activity_at=db.scalar(
            select(func.max(Activity.occurred_at)).where(
                Activity.customer_id == customer_id
            )
        ),
        links={
            "properties": f"/properties?customer_id={customer_id}",
            "quotes": f"/quotes?customer_id={customer_id}",
            "agreements": f"/agreements?customer_id={customer_id}",
            "jobs": f"/jobs?customer_id={customer_id}",
            "invoices": f"/invoices?customer_id={customer_id}",
            "payments": f"/payments?customer_id={customer_id}",
            "photos": f"/photos?customer_id={customer_id}",
            "activities": f"{base}/activities",
            "contacts": f"{base}/contacts",
        },
    )


# ---------- contacts ----------


@router.get("/customers/{customer_id}/contacts", response_model=list[ContactOut])
def list_contacts(customer_id: int, db: Session = Depends(get_db)):
    return load_customer(db, customer_id).contacts


@router.post(
    "/customers/{customer_id}/contacts",
    response_model=ContactOut,
    status_code=status.HTTP_201_CREATED,
)
def create_contact(
    customer_id: int, data: ContactCreate, db: Session = Depends(get_db)
):
    load_customer(db, customer_id)
    if data.is_primary:
        _clear_primary(db, customer_id, data.kind)
    contact = CustomerContact(customer_id=customer_id, **data.model_dump())
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: int, data: ContactUpdate, db: Session = Depends(get_db)):
    contact = get_or_404(db, CustomerContact, contact_id, "Contact")
    changes = data.model_dump(exclude_unset=True)
    if changes.get("is_primary", contact.is_primary):
        _clear_primary(
            db,
            contact.customer_id,
            changes.get("kind", contact.kind),
            except_id=contact.id,
        )
    apply_patch(contact, data)
    db.commit()
    db.refresh(contact)
    return contact


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(contact_id: int, db: Session = Depends(get_db)):
    db.delete(get_or_404(db, CustomerContact, contact_id, "Contact"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- activity history ----------


def _check_activity_property(db: Session, customer_id: int, property_id: int | None):
    if property_id is None:
        return
    prop = require_exists(db, Property, property_id, "Property")
    if prop.customer_id != customer_id:
        raise unprocessable("Property belongs to a different customer")


@router.get("/customers/{customer_id}/activities", response_model=list[ActivityOut])
def list_activities(
    customer_id: int,
    property_id: int | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    """The customer's history, newest first."""
    get_or_404(db, Customer, customer_id)
    stmt = select(Activity).where(Activity.customer_id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Activity.property_id == property_id)
    stmt = stmt.order_by(Activity.occurred_at.desc(), Activity.id.desc())
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.get("/activities/follow-ups", response_model=list[ActivityOut])
def due_follow_ups(
    through: date | None = Query(None, description="Default: today"),
    db: Session = Depends(get_db),
):
    """Activities with a follow-up date on or before the given date."""
    when = through or today()
    return db.scalars(
        select(Activity)
        .where(Activity.follow_up_on <= when)
        .order_by(Activity.follow_up_on, Activity.id)
    ).all()


@router.post(
    "/activities", response_model=ActivityOut, status_code=status.HTTP_201_CREATED
)
def create_activity(
    data: ActivityCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_exists(db, Customer, data.customer_id, "Customer")
    _check_activity_property(db, data.customer_id, data.property_id)
    fields = data.model_dump()
    fields["occurred_at"] = data.occurred_at or datetime.now(UTC)
    activity = Activity(**fields, created_by_id=user.id)
    db.add(activity)
    db.commit()
    db.refresh(activity)
    return activity


@router.patch("/activities/{activity_id}", response_model=ActivityOut)
def update_activity(
    activity_id: int, data: ActivityUpdate, db: Session = Depends(get_db)
):
    activity = get_or_404(db, Activity, activity_id, "Activity")
    if "property_id" in data.model_fields_set:
        _check_activity_property(db, activity.customer_id, data.property_id)
    apply_patch(activity, data)
    db.commit()
    db.refresh(activity)
    return activity


@router.delete("/activities/{activity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_activity(activity_id: int, db: Session = Depends(get_db)):
    db.delete(get_or_404(db, Activity, activity_id, "Activity"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
