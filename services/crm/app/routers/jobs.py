from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Job, JobCallback, Payment
from ..schemas import (
    CallbackCreate,
    CallbackOut,
    CallbackUpdate,
    JobOut,
    JobUpdate,
    PaymentCreate,
    PaymentOut,
)

router = APIRouter(tags=["jobs"])


def _job_query():
    return select(Job).options(selectinload(Job.payments), selectinload(Job.callbacks))


def _load_job(db: Session, job_id: int) -> Job:
    # populate_existing refreshes the calculated columns (amount paid, is_open)
    # after a payment or callback changed in this request.
    job = db.scalar(
        _job_query().where(Job.id == job_id).execution_options(populate_existing=True)
    )
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _get_or_404(db: Session, model, obj_id: int, name: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} not found")
    return obj


# ---------- jobs ----------


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(
    customer_id: int | None = None,
    open_: bool | None = Query(
        None,
        alias="open",
        description="true: unpaid or waiting on a callback; false: closed",
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = _job_query().order_by(Job.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Job.customer_id == customer_id)
    if open_ is not None:
        stmt = stmt.where(Job.is_open if open_ else ~Job.is_open)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    return _load_job(db, job_id)


@router.patch("/jobs/{job_id}", response_model=JobOut)
def update_job(job_id: int, data: JobUpdate, db: Session = Depends(get_db)):
    """Adjust the amount due, record work completion, or cancel the job."""
    job = _load_job(db, job_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(job, field, value)
    db.commit()
    return _load_job(db, job_id)


# ---------- payments ----------


@router.post(
    "/jobs/{job_id}/payments",
    response_model=PaymentOut,
    status_code=status.HTTP_201_CREATED,
    tags=["payments"],
)
def add_payment(job_id: int, data: PaymentCreate, db: Session = Depends(get_db)):
    _get_or_404(db, Job, job_id, "Job")
    fields = data.model_dump(exclude_none=True)  # unset received_on -> DB default
    payment = Payment(job_id=job_id, **fields)
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


@router.delete(
    "/payments/{payment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["payments"],
)
def delete_payment(payment_id: int, db: Session = Depends(get_db)):
    """Remove a payment entered by mistake."""
    db.delete(_get_or_404(db, Payment, payment_id, "Payment"))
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
    """Record that someone needs to go back to the job site."""
    _get_or_404(db, Job, job_id, "Job")
    callback = JobCallback(job_id=job_id, **data.model_dump())
    db.add(callback)
    db.commit()
    db.refresh(callback)
    return callback


@router.patch(
    "/callbacks/{callback_id}", response_model=CallbackOut, tags=["callbacks"]
)
def update_callback(
    callback_id: int, data: CallbackUpdate, db: Session = Depends(get_db)
):
    callback = _get_or_404(db, JobCallback, callback_id, "Callback")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(callback, field, value)
    db.commit()
    db.refresh(callback)
    return callback


@router.post(
    "/callbacks/{callback_id}/complete",
    response_model=CallbackOut,
    tags=["callbacks"],
)
def complete_callback(callback_id: int, db: Session = Depends(get_db)):
    """Mark the return visit as done."""
    callback = _get_or_404(db, JobCallback, callback_id, "Callback")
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
    db.delete(_get_or_404(db, JobCallback, callback_id, "Callback"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
