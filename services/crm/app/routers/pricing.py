from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..db import get_db, today
from ..models import (
    Agreement,
    AgreementPrice,
    AgreementPriceTier,
    AgreementStatus,
    Customer,
    CustomerStatus,
    Property,
    Quote,
    QuoteItem,
    QuoteItemTier,
    QuoteStatus,
    Service,
    ServiceCategory,
)
from ..pricing import PricingError, price_service
from ..schemas.pricing import (
    AgreementCreate,
    AgreementOut,
    AgreementUpdate,
    PriceIn,
    PriceOut,
    PriceQuote,
    QuoteAccept,
    QuoteCreate,
    QuoteItemIn,
    QuoteOut,
    QuoteUpdate,
    ServiceCreate,
    ServiceOut,
    ServiceUpdate,
)
from .common import (
    Limit,
    Offset,
    apply_patch,
    conflict,
    get_or_404,
    require_exists,
    unprocessable,
)

router = APIRouter()

OPEN_QUOTE = (QuoteStatus.draft, QuoteStatus.sent)
CLOSED_QUOTE = (QuoteStatus.declined, QuoteStatus.expired, QuoteStatus.withdrawn)
FINISHED_AGREEMENT = (AgreementStatus.ended, AgreementStatus.cancelled)


def _active_service(db: Session, service_id: int) -> Service:
    service = require_exists(db, Service, service_id, f"Service {service_id}")
    if not service.is_active:
        raise unprocessable(f"Service {service.name!r} is inactive")
    return service


# ---------- services ----------


@router.get("/services", response_model=list[ServiceOut], tags=["services"])
def list_services(
    category: ServiceCategory | None = None,
    active: bool | None = True,
    db: Session = Depends(get_db),
):
    stmt = select(Service).order_by(Service.category, Service.name)
    if category is not None:
        stmt = stmt.where(Service.category == category)
    if active is not None:
        stmt = stmt.where(Service.is_active.is_(active))
    return db.scalars(stmt).all()


@router.post(
    "/services",
    response_model=ServiceOut,
    status_code=status.HTTP_201_CREATED,
    tags=["services"],
)
def create_service(data: ServiceCreate, db: Session = Depends(get_db)):
    service = Service(**data.model_dump())
    db.add(service)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("A service with that name already exists") from exc
    db.refresh(service)
    return service


@router.patch("/services/{service_id}", response_model=ServiceOut, tags=["services"])
def update_service(service_id: int, data: ServiceUpdate, db: Session = Depends(get_db)):
    """Services in use can't be deleted; set is_active to false to retire one."""
    service = get_or_404(db, Service, service_id)
    apply_patch(service, data)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("A service with that name already exists") from exc
    db.refresh(service)
    return service


# ---------- quotes ----------


def _quote_query():
    return select(Quote).options(
        selectinload(Quote.items).selectinload(QuoteItem.tiers)
    )


def load_quote(db: Session, quote_id: int) -> Quote:
    quote = db.scalar(
        _quote_query()
        .where(Quote.id == quote_id)
        .execution_options(populate_existing=True)
    )
    if quote is None:
        get_or_404(db, Quote, quote_id)
    return quote


def _build_quote_items(db: Session, items: list[QuoteItemIn]) -> list[QuoteItem]:
    built = []
    for pos, item in enumerate(items, 1):
        service = _active_service(db, item.service_id)
        built.append(
            QuoteItem(
                position=pos,
                service_id=service.id,
                description=item.description or service.name,
                billing_unit=item.billing_unit or service.billing_unit,
                quantity=item.quantity,
                unit_price=item.unit_price,
                activation_depth_in=item.activation_depth_in,
                tiers=[QuoteItemTier(**t.model_dump()) for t in item.tiers],
            )
        )
    return built


def _promote_customer(db: Session, property_id: int, to: CustomerStatus) -> None:
    """Move a customer forward (lead -> quoted -> active); never backward."""
    order = [CustomerStatus.lead, CustomerStatus.quoted, CustomerStatus.active]
    customer = db.get(Customer, db.get(Property, property_id).customer_id)
    if customer.status in order and order.index(customer.status) < order.index(to):
        customer.status = to


@router.get("/quotes", response_model=list[QuoteOut], tags=["quotes"])
def list_quotes(
    customer_id: int | None = None,
    property_id: int | None = None,
    status_: QuoteStatus | None = Query(None, alias="status"),
    limit: Limit = 50,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = _quote_query().order_by(Quote.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Quote.customer_id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Quote.property_id == property_id)
    if status_ is not None:
        stmt = stmt.where(Quote.status == status_)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/quotes",
    response_model=QuoteOut,
    status_code=status.HTTP_201_CREATED,
    tags=["quotes"],
)
def create_quote(data: QuoteCreate, db: Session = Depends(get_db)):
    require_exists(db, Property, data.property_id, "Property")
    fields = data.model_dump(exclude={"items"}, exclude_none=True)
    quote = Quote(**fields, items=_build_quote_items(db, data.items))
    db.add(quote)
    db.commit()
    return load_quote(db, quote.id)


@router.get("/quotes/{quote_id}", response_model=QuoteOut, tags=["quotes"])
def get_quote(quote_id: int, db: Session = Depends(get_db)):
    return load_quote(db, quote_id)


@router.patch("/quotes/{quote_id}", response_model=QuoteOut, tags=["quotes"])
def update_quote(quote_id: int, data: QuoteUpdate, db: Session = Depends(get_db)):
    """Edit a quote or move it between draft, sent, declined, expired, withdrawn.

    Accepted quotes are kept as history and can't be edited (except notes).
    """
    quote = load_quote(db, quote_id)
    changes = data.model_fields_set - {"notes"}
    if quote.status == QuoteStatus.accepted and changes:
        raise conflict("Accepted quotes can't be changed; edit the agreement instead")

    new_status = data.status
    if new_status == QuoteStatus.accepted:
        raise conflict("Use POST /quotes/{id}/accept to accept a quote")
    if data.items is not None:
        if (new_status or quote.status) not in OPEN_QUOTE:
            raise conflict("Items can only be changed on draft or sent quotes")
        quote.items = _build_quote_items(db, data.items)

    apply_patch(quote, data, exclude={"items"})
    if new_status is not None:
        if new_status == QuoteStatus.sent:
            quote.sent_on = quote.sent_on or today()
            _promote_customer(db, quote.property_id, CustomerStatus.quoted)
        quote.closed_on = today() if new_status in CLOSED_QUOTE else None
    db.commit()
    return load_quote(db, quote_id)


@router.post("/quotes/{quote_id}/accept", response_model=AgreementOut, tags=["quotes"])
def accept_quote(
    quote_id: int, data: QuoteAccept | None = None, db: Session = Depends(get_db)
):
    """Accept a quote: creates an agreement holding copies of the quoted prices."""
    data = data or QuoteAccept()
    quote = load_quote(db, quote_id)
    if quote.status not in OPEN_QUOTE:
        raise conflict(
            f"Quote is {quote.status}; only draft or sent quotes can be accepted"
        )
    if not quote.items:
        raise unprocessable("Quote has no items")

    accepted_on = data.accepted_on or today()
    start = data.start_date or accepted_on
    if data.end_date and data.end_date < start:
        raise unprocessable("end_date must be on or after start_date")

    agreement = Agreement(
        property_id=quote.property_id,
        quote_id=quote.id,
        name=data.agreement_name or quote.title,
        status=AgreementStatus.active if start <= today() else AgreementStatus.pending,
        start_date=start,
        end_date=data.end_date,
        activation_depth_in=data.activation_depth_in,
        billing_method=data.billing_method,
        special_terms=data.special_terms,
        instructions=data.instructions,
        prices=[
            AgreementPrice(
                service_id=item.service_id,
                billing_unit=item.billing_unit,
                rate=item.unit_price,
                activation_depth_in=item.activation_depth_in,
                effective_from=start,
                notes=item.description,
                tiers=[
                    AgreementPriceTier(
                        min_depth_in=t.min_depth_in,
                        max_depth_in=t.max_depth_in,
                        rate=t.rate,
                    )
                    for t in item.tiers
                ],
            )
            for item in quote.items
        ],
    )
    quote.status = QuoteStatus.accepted
    quote.accepted_on = accepted_on
    _promote_customer(db, quote.property_id, CustomerStatus.active)
    db.add(agreement)
    db.commit()
    return load_agreement(db, agreement.id)


@router.delete(
    "/quotes/{quote_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["quotes"]
)
def delete_quote(quote_id: int, db: Session = Depends(get_db)):
    quote = load_quote(db, quote_id)
    if quote.status != QuoteStatus.draft:
        raise conflict("Only draft quotes can be deleted; withdraw it instead")
    db.delete(quote)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- agreements ----------


def _agreement_query():
    return select(Agreement).options(
        selectinload(Agreement.prices).selectinload(AgreementPrice.tiers)
    )


def load_agreement(db: Session, agreement_id: int) -> Agreement:
    agreement = db.scalar(
        _agreement_query()
        .where(Agreement.id == agreement_id)
        .execution_options(populate_existing=True)
    )
    if agreement is None:
        get_or_404(db, Agreement, agreement_id)
    return agreement


def _new_price(db: Session, data: PriceIn, effective_from: date) -> AgreementPrice:
    service = _active_service(db, data.service_id)
    return AgreementPrice(
        service_id=service.id,
        billing_unit=data.billing_unit or service.billing_unit,
        rate=data.rate,
        activation_depth_in=data.activation_depth_in,
        effective_from=effective_from,
        notes=data.notes,
        tiers=[AgreementPriceTier(**t.model_dump()) for t in data.tiers],
    )


@router.get("/agreements", response_model=list[AgreementOut], tags=["agreements"])
def list_agreements(
    customer_id: int | None = None,
    property_id: int | None = None,
    status_: AgreementStatus | None = Query(None, alias="status"),
    covers: date | None = Query(None, description="In effect on this date"),
    limit: Limit = 50,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = _agreement_query().order_by(Agreement.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Agreement.customer_id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Agreement.property_id == property_id)
    if status_ is not None:
        stmt = stmt.where(Agreement.status == status_)
    if covers is not None:
        stmt = stmt.where(
            Agreement.start_date <= covers,
            (Agreement.end_date.is_(None)) | (Agreement.end_date >= covers),
        )
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/agreements",
    response_model=AgreementOut,
    status_code=status.HTTP_201_CREATED,
    tags=["agreements"],
)
def create_agreement(data: AgreementCreate, db: Session = Depends(get_db)):
    """Create an agreement directly (without a quote)."""
    require_exists(db, Property, data.property_id, "Property")
    services = [p.service_id for p in data.prices]
    if len(services) != len(set(services)):
        raise unprocessable("Each service can only have one price per agreement")
    agreement = Agreement(
        **data.model_dump(exclude={"prices"}),
        prices=[
            _new_price(db, p, p.effective_from or data.start_date) for p in data.prices
        ],
    )
    db.add(agreement)
    db.commit()
    return load_agreement(db, agreement.id)


@router.get(
    "/agreements/{agreement_id}", response_model=AgreementOut, tags=["agreements"]
)
def get_agreement(agreement_id: int, db: Session = Depends(get_db)):
    return load_agreement(db, agreement_id)


@router.patch(
    "/agreements/{agreement_id}", response_model=AgreementOut, tags=["agreements"]
)
def update_agreement(
    agreement_id: int, data: AgreementUpdate, db: Session = Depends(get_db)
):
    """Change status (pause, end, cancel...), dates or terms. Prices: see /prices."""
    agreement = load_agreement(db, agreement_id)
    apply_patch(agreement, data)
    if agreement.end_date and agreement.end_date < agreement.start_date:
        raise unprocessable("end_date must be on or after start_date")
    db.commit()
    return load_agreement(db, agreement_id)


@router.get(
    "/agreements/{agreement_id}/prices",
    response_model=list[PriceOut],
    tags=["agreements"],
)
def list_prices(
    agreement_id: int,
    history: bool = Query(False, description="Include prices that have ended"),
    service_id: int | None = None,
    db: Session = Depends(get_db),
):
    agreement = load_agreement(db, agreement_id)
    prices = agreement.prices if history else agreement.current_prices
    return [p for p in prices if service_id is None or p.service_id == service_id]


@router.post(
    "/agreements/{agreement_id}/prices",
    response_model=AgreementOut,
    status_code=status.HTTP_201_CREATED,
    tags=["agreements"],
)
def change_price(agreement_id: int, data: PriceIn, db: Session = Depends(get_db)):
    """Add or change a service's price. The old price is kept, ending the day before."""
    agreement = load_agreement(db, agreement_id)
    if agreement.status in FINISHED_AGREEMENT:
        raise conflict(f"Agreement is {agreement.status}")
    starts = data.effective_from or max(today(), agreement.start_date)

    for old in agreement.prices:
        if old.service_id != data.service_id:
            continue
        if old.effective_from >= starts:
            raise conflict(
                f"A price for this service already starts on {old.effective_from}; "
                "new prices must start after it"
            )
        if old.effective_to is None or old.effective_to >= starts:
            old.effective_to = starts - timedelta(days=1)

    agreement.prices.append(_new_price(db, data, starts))
    db.commit()
    return load_agreement(db, agreement_id)


@router.get(
    "/agreements/{agreement_id}/price",
    response_model=PriceQuote,
    tags=["agreements"],
)
def preview_price(
    agreement_id: int,
    service_id: int,
    on: date | None = Query(None, description="Default: today"),
    depth_in: Decimal | None = Query(None, ge=0, description="Snowfall in inches"),
    db: Session = Depends(get_db),
):
    """What one unit of a service costs under this agreement for a snowfall."""
    agreement = load_agreement(db, agreement_id)
    when = on or today()
    try:
        result = price_service(agreement, service_id, when, depth_in)
    except PricingError as exc:
        raise unprocessable(str(exc)) from exc
    return PriceQuote(
        agreement_id=agreement.id,
        service_id=service_id,
        on=when,
        depth_in=depth_in,
        billing_unit=result.price.billing_unit,
        unit_price=result.unit_price,
        note=result.note,
    )
