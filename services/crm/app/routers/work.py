from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, selectinload

from ..config import LOCAL_TIMEZONE
from ..db import get_db, today
from ..models import (
    Agreement,
    AgreementPrice,
    AgreementStatus,
    Invoice,
    InvoiceItem,
    InvoiceState,
    Job,
    JobCallback,
    JobExcavationDetails,
    JobItem,
    JobRetainingWallDetails,
    JobSnowDetails,
    JobStatus,
    JobType,
    Property,
    PropertyStatus,
    SnowEvent,
)
from ..pricing import PricingError, price_service
from ..schemas.work import (
    DETAIL_FIELDS,
    CallbackCreate,
    CallbackOut,
    CallbackUpdate,
    JobComplete,
    JobCreate,
    JobItemIn,
    JobOut,
    JobSiteOut,
    JobUpdate,
    ScheduleEventJobs,
    SnowDetailsIn,
    SnowEventCreate,
    SnowEventOut,
    SnowEventUpdate,
    check_details_match_type,
)
from .common import (
    Limit,
    Offset,
    apply_patch,
    conflict,
    day_end,
    day_start,
    get_or_404,
    require_exists,
    unprocessable,
)
from .pricing import _active_service

router = APIRouter()

OPEN_JOB = (JobStatus.scheduled, JobStatus.in_progress)


# ---------- snow events ----------


@router.get("/snow-events", response_model=list[SnowEventOut], tags=["snow events"])
def list_snow_events(
    since: date | None = None,
    until: date | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = select(SnowEvent).order_by(SnowEvent.started_at.desc())
    if since:
        stmt = stmt.where(SnowEvent.started_at >= day_start(since))
    if until:
        stmt = stmt.where(SnowEvent.started_at < day_end(until))
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/snow-events",
    response_model=SnowEventOut,
    status_code=status.HTTP_201_CREATED,
    tags=["snow events"],
)
def create_snow_event(data: SnowEventCreate, db: Session = Depends(get_db)):
    event = SnowEvent(**data.model_dump())
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


@router.get(
    "/snow-events/{event_id}", response_model=SnowEventOut, tags=["snow events"]
)
def get_snow_event(event_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, SnowEvent, event_id, "Snow event")


@router.patch(
    "/snow-events/{event_id}", response_model=SnowEventOut, tags=["snow events"]
)
def update_snow_event(
    event_id: int, data: SnowEventUpdate, db: Session = Depends(get_db)
):
    event = get_or_404(db, SnowEvent, event_id, "Snow event")
    apply_patch(event, data)
    if event.ended_at and event.ended_at < event.started_at:
        raise unprocessable("ended_at must be after started_at")
    db.commit()
    db.refresh(event)
    return event


@router.post(
    "/snow-events/{event_id}/jobs",
    response_model=list[JobOut],
    status_code=status.HTTP_201_CREATED,
    tags=["snow events"],
)
def schedule_event_jobs(
    event_id: int, data: ScheduleEventJobs, db: Session = Depends(get_db)
):
    """Schedule one job per property for this storm (agreements picked for you)."""
    event = get_or_404(db, SnowEvent, event_id, "Snow event")
    if len(set(data.property_ids)) != len(data.property_ids):
        raise unprocessable("property_ids has duplicates")
    jobs = []
    for pid in data.property_ids:
        prop = _open_property(db, pid)
        job = Job(
            job_type=JobType.snow,
            property_id=prop.id,
            scheduled_at=data.scheduled_at,
            snow=JobSnowDetails(snow_event_id=event.id),
        )
        job.agreement_id = _default_agreement_id(db, prop.id, _job_date(job, event))
        db.add(job)
        jobs.append(job)
    db.commit()
    return [load_job(db, j.id) for j in jobs]


# ---------- jobs ----------


def _job_query():
    return select(Job).options(
        selectinload(Job.items),
        selectinload(Job.callbacks),
        selectinload(Job.snow),
        selectinload(Job.excavation),
        selectinload(Job.retaining_wall),
    )


DETAIL_MODELS = {
    JobType.snow: JobSnowDetails,
    JobType.excavation: JobExcavationDetails,
    JobType.retaining_wall: JobRetainingWallDetails,
}


def _set_details(db: Session, job: Job, data: BaseModel | None, patch: bool) -> None:
    """Create the details row for the job's type, or update it from data.

    Types without a details table ignore this. On create (patch=False) every
    field in data is used; on patch only the fields that were sent.
    """
    model = DETAIL_MODELS.get(job.job_type)
    if model is None:
        return
    field = DETAIL_FIELDS[job.job_type]
    details = getattr(job, field)
    if details is None:
        details = model()
        setattr(job, field, details)
    if data is None:
        return
    values = data.model_dump(exclude_unset=patch)
    if isinstance(data, SnowDetailsIn) and values.get("snow_event_id") is not None:
        require_exists(db, SnowEvent, values["snow_event_id"], "Snow event")
    for key, value in values.items():
        setattr(details, key, value)


def _change_type(db: Session, job: Job, new_type: JobType) -> None:
    """Switch a job's type, dropping the old type's details first."""
    if new_type == job.job_type:
        return
    old_field = DETAIL_FIELDS.get(job.job_type)
    if old_field and getattr(job, old_field) is not None:
        setattr(job, old_field, None)
        db.flush()  # delete the old details before the type changes
    job.job_type = new_type


def load_job(db: Session, job_id: int) -> Job:
    job = db.scalar(
        _job_query().where(Job.id == job_id).execution_options(populate_existing=True)
    )
    if job is None:
        get_or_404(db, Job, job_id)
    return job


def _open_property(db: Session, property_id: int) -> Property:
    prop = require_exists(db, Property, property_id, f"Property {property_id}")
    if prop.status != PropertyStatus.active:
        raise unprocessable(f"Property {property_id} is inactive")
    return prop


def _job_date(job: Job, event: SnowEvent | None = None) -> date:
    """The date used to pick the agreement and price in effect."""
    when = job.completed_at or job.started_at or job.scheduled_at
    if when is None and event is not None:
        when = event.started_at
    return when.astimezone(LOCAL_TIMEZONE).date() if when else today()


def _default_agreement_id(db: Session, property_id: int, on: date) -> int | None:
    ids = db.scalars(
        select(Agreement.id).where(
            Agreement.property_id == property_id,
            Agreement.status == AgreementStatus.active,
            Agreement.start_date <= on,
            (Agreement.end_date.is_(None)) | (Agreement.end_date >= on),
        )
    ).all()
    return ids[0] if len(ids) == 1 else None


def _check_agreement(db: Session, property_id: int, agreement_id: int | None) -> None:
    if agreement_id is None:
        return
    agreement = require_exists(db, Agreement, agreement_id, "Agreement")
    if agreement.property_id != property_id:
        raise unprocessable("Agreement is for a different property")


def _load_agreement_with_prices(db: Session, agreement_id: int) -> Agreement:
    return db.scalar(
        select(Agreement)
        .where(Agreement.id == agreement_id)
        .options(selectinload(Agreement.prices).selectinload(AgreementPrice.tiers))
    )


def _build_job_item(db: Session, job: Job, item: JobItemIn) -> JobItem:
    service = _active_service(db, item.service_id)
    unit_price, note = item.unit_price, None
    billing_unit = item.billing_unit or service.billing_unit
    if unit_price is None:
        unit_price, note, unit = _agreement_price(db, job, service.id)
        billing_unit = item.billing_unit or unit
    return JobItem(
        service_id=service.id,
        description=item.description or service.name,
        billing_unit=billing_unit,
        quantity=item.quantity,
        unit_price=unit_price,
        pricing_note=note,
    )


def _agreement_price(db: Session, job: Job, service_id: int):
    if job.agreement_id is None:
        raise unprocessable(
            "Job has no agreement; give a unit_price or set the job's agreement"
        )
    event = db.get(SnowEvent, job.snow_event_id) if job.snow_event_id else None
    depth = job.measured_depth_in
    if depth is None and event is not None:
        depth = event.snowfall_in
    agreement = _load_agreement_with_prices(db, job.agreement_id)
    try:
        result = price_service(agreement, service_id, _job_date(job, event), depth)
    except PricingError as exc:
        raise unprocessable(str(exc)) from exc
    return result.unit_price, result.note, result.price.billing_unit


def _invoiced(db: Session, job_item_id: int) -> bool:
    return bool(
        db.scalar(
            select(
                exists()
                .where(InvoiceItem.job_item_id == job_item_id)
                .where(InvoiceItem.invoice_id == Invoice.id)
                .where(Invoice.state != InvoiceState.void)
            )
        )
    )


@router.get("/jobs", response_model=list[JobOut], tags=["jobs"])
def list_jobs(
    customer_id: int | None = None,
    property_id: int | None = None,
    job_type: JobType | None = None,
    snow_event_id: int | None = None,
    agreement_id: int | None = None,
    status_: JobStatus | None = Query(None, alias="status"),
    since: date | None = Query(None, description="Scheduled or completed on/after"),
    until: date | None = Query(None, description="Scheduled or completed on/before"),
    limit: Limit = 100,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = _job_query().order_by(Job.scheduled_at.desc().nulls_last(), Job.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Job.customer_id == customer_id)
    if property_id is not None:
        stmt = stmt.where(Job.property_id == property_id)
    if job_type is not None:
        stmt = stmt.where(Job.job_type == job_type)
    if snow_event_id is not None:
        stmt = stmt.where(Job.snow.has(JobSnowDetails.snow_event_id == snow_event_id))
    if agreement_id is not None:
        stmt = stmt.where(Job.agreement_id == agreement_id)
    if status_ is not None:
        stmt = stmt.where(Job.status == status_)
    # A job's date is when it was completed, or else when it is scheduled.
    job_time = func.coalesce(Job.completed_at, Job.scheduled_at)
    if since:
        stmt = stmt.where(job_time >= day_start(since))
    if until:
        stmt = stmt.where(job_time < day_end(until))
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.post(
    "/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED, tags=["jobs"]
)
def create_job(data: JobCreate, db: Session = Depends(get_db)):
    prop = _open_property(db, data.property_id)
    job = Job(
        **data.model_dump(exclude={"items", *DETAIL_FIELDS.values()}),
    )
    field = DETAIL_FIELDS.get(data.job_type)
    _set_details(db, job, getattr(data, field) if field else None, patch=False)
    event = db.get(SnowEvent, job.snow_event_id) if job.snow_event_id else None
    if data.agreement_id is None:
        job.agreement_id = _default_agreement_id(db, prop.id, _job_date(job, event))
    else:
        _check_agreement(db, prop.id, data.agreement_id)
    job.items = [_build_job_item(db, job, item) for item in data.items]
    db.add(job)
    db.commit()
    return load_job(db, job.id)


@router.get("/jobs/{job_id}", response_model=JobOut, tags=["jobs"])
def get_job(job_id: int, db: Session = Depends(get_db)):
    return load_job(db, job_id)


@router.get("/jobs/{job_id}/site", response_model=JobSiteOut, tags=["jobs"])
def job_site(job_id: int, db: Session = Depends(get_db)):
    """The job's address and coordinates (used by the tracking app)."""
    job = load_job(db, job_id)
    prop = db.get(Property, job.property_id)
    return JobSiteOut(
        job_id=job.id,
        job_type=job.job_type,
        status=job.status,
        customer_id=prop.customer_id,
        property_id=prop.id,
        street=prop.street,
        street2=prop.street2,
        city=prop.city,
        state=prop.state,
        postal_code=prop.postal_code,
        latitude=prop.latitude,
        longitude=prop.longitude,
    )


@router.patch("/jobs/{job_id}", response_model=JobOut, tags=["jobs"])
def update_job(job_id: int, data: JobUpdate, db: Session = Depends(get_db)):
    """Edit type, times, notes, links or type details.

    Use /start, /complete, /cancel for status.
    """
    job = load_job(db, job_id)
    if "agreement_id" in data.model_fields_set:
        _check_agreement(db, job.property_id, data.agreement_id)
    new_type = data.job_type or job.job_type
    try:
        check_details_match_type(data, new_type)
    except ValueError as exc:
        raise unprocessable(str(exc)) from exc
    if data.job_type is not None:
        _change_type(db, job, data.job_type)
    apply_patch(job, data, exclude={"job_type", *DETAIL_FIELDS.values()})
    field = DETAIL_FIELDS.get(job.job_type)
    _set_details(db, job, getattr(data, field) if field else None, patch=True)
    db.commit()
    return load_job(db, job_id)


def _transition(job: Job, allowed: tuple[JobStatus, ...], to: JobStatus) -> None:
    if job.status not in allowed:
        raise conflict(
            f"Job is {job.status}; must be {' or '.join(s.value for s in allowed)}"
        )
    job.status = to


@router.post("/jobs/{job_id}/start", response_model=JobOut, tags=["jobs"])
def start_job(job_id: int, db: Session = Depends(get_db)):
    job = load_job(db, job_id)
    _transition(job, (JobStatus.scheduled,), JobStatus.in_progress)
    job.started_at = job.started_at or datetime.now(UTC)
    db.commit()
    return load_job(db, job_id)


@router.post("/jobs/{job_id}/complete", response_model=JobOut, tags=["jobs"])
def complete_job(
    job_id: int, data: JobComplete | None = None, db: Session = Depends(get_db)
):
    data = data or JobComplete()
    job = load_job(db, job_id)
    _transition(job, OPEN_JOB, JobStatus.completed)
    job.completed_at = data.completed_at or datetime.now(UTC)
    job.started_at = job.started_at or job.completed_at
    if data.measured_depth_in is not None:
        if job.snow is None:
            raise unprocessable("measured_depth_in is only for snow jobs")
        job.snow.measured_depth_in = data.measured_depth_in
    if data.work_notes is not None:
        job.work_notes = data.work_notes
    db.commit()
    return load_job(db, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut, tags=["jobs"])
def cancel_job(job_id: int, db: Session = Depends(get_db)):
    job = load_job(db, job_id)
    _transition(job, OPEN_JOB, JobStatus.cancelled)
    db.commit()
    return load_job(db, job_id)


# ---------- services performed ----------


@router.post(
    "/jobs/{job_id}/items",
    response_model=JobOut,
    status_code=status.HTTP_201_CREATED,
    tags=["jobs"],
)
def add_job_item(job_id: int, data: JobItemIn, db: Session = Depends(get_db)):
    """Record a service performed. No unit_price = priced from the agreement."""
    job = load_job(db, job_id)
    if job.status == JobStatus.cancelled:
        raise conflict("Job is cancelled")
    job.items.append(_build_job_item(db, job, data))
    db.commit()
    return load_job(db, job_id)


@router.post("/jobs/{job_id}/reprice", response_model=JobOut, tags=["jobs"])
def reprice_job(job_id: int, db: Session = Depends(get_db)):
    """Re-price agreement-priced items, e.g. after recording the measured depth.

    Items with a manually entered price, and items already invoiced, are left alone.
    """
    job = load_job(db, job_id)
    for item in job.items:
        if item.pricing_note is None or _invoiced(db, item.id):
            continue
        item.unit_price, item.pricing_note, _ = _agreement_price(
            db, job, item.service_id
        )
    db.commit()
    return load_job(db, job_id)


@router.delete(
    "/job-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["jobs"]
)
def delete_job_item(item_id: int, db: Session = Depends(get_db)):
    item = get_or_404(db, JobItem, item_id, "Job item")
    if _invoiced(db, item.id):
        raise conflict("Item is on an invoice; void the invoice first")
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- callbacks ----------


@router.post(
    "/jobs/{job_id}/callbacks",
    response_model=CallbackOut,
    status_code=status.HTTP_201_CREATED,
    tags=["callbacks"],
)
def add_callback(job_id: int, data: CallbackCreate, db: Session = Depends(get_db)):
    """Record that someone needs to go back to the site."""
    get_or_404(db, Job, job_id)
    callback = JobCallback(job_id=job_id, **data.model_dump())
    db.add(callback)
    db.commit()
    db.refresh(callback)
    return callback


@router.get("/callbacks", response_model=list[CallbackOut], tags=["callbacks"])
def list_callbacks(
    outstanding: bool | None = Query(None, description="true: not yet completed"),
    customer_id: int | None = None,
    db: Session = Depends(get_db),
):
    stmt = select(JobCallback).order_by(
        JobCallback.scheduled_for.nulls_last(), JobCallback.id
    )
    if outstanding is not None:
        done = JobCallback.completed_at.is_not(None)
        stmt = stmt.where(~done if outstanding else done)
    if customer_id is not None:
        stmt = stmt.where(
            JobCallback.job_id.in_(select(Job.id).where(Job.customer_id == customer_id))
        )
    return db.scalars(stmt).all()


@router.patch(
    "/callbacks/{callback_id}", response_model=CallbackOut, tags=["callbacks"]
)
def update_callback(
    callback_id: int, data: CallbackUpdate, db: Session = Depends(get_db)
):
    callback = get_or_404(db, JobCallback, callback_id, "Callback")
    apply_patch(callback, data)
    db.commit()
    db.refresh(callback)
    return callback


@router.post(
    "/callbacks/{callback_id}/complete", response_model=CallbackOut, tags=["callbacks"]
)
def complete_callback(callback_id: int, db: Session = Depends(get_db)):
    callback = get_or_404(db, JobCallback, callback_id, "Callback")
    if callback.completed_at is None:
        callback.completed_at = datetime.now(UTC)
        db.commit()
        db.refresh(callback)
    return callback


@router.delete(
    "/callbacks/{callback_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["callbacks"],
)
def delete_callback(callback_id: int, db: Session = Depends(get_db)):
    db.delete(get_or_404(db, JobCallback, callback_id, "Callback"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
