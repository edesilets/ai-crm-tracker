from decimal import Decimal

import pytest
from fastapi.dependencies.utils import get_flat_dependant
from sqlalchemy import func, select, text

from app import storage
from app.db import SessionLocal, engine
from app.main import app
from app.models import (
    Customer,
    InvoiceItem,
    Job,
    JobStatus,
    JobType,
    Property,
    PropertyPhoto,
)
from app.seed import MAX_ROWS, SeedError, seed

from .conftest import ok


def run_seed(**kwargs) -> dict[str, int]:
    with SessionLocal() as db:
        counts = seed(db, **kwargs)
        db.commit()
    return counts


def test_seed_fills_every_table_within_the_limit():
    counts = run_seed(customers=MAX_ROWS, random_seed=7)

    assert counts["customers"] == MAX_ROWS
    assert all(n <= MAX_ROWS for n in counts.values()), counts
    for table in ("properties", "quotes", "agreements", "jobs", "invoices"):
        assert counts[table] > 0, table


def test_seed_refuses_a_database_with_customers():
    run_seed(customers=5, random_seed=1)
    with pytest.raises(SeedError, match="already has customers"):
        run_seed(customers=5)


def test_seed_rejects_more_than_the_limit():
    with pytest.raises(SeedError):
        run_seed(customers=MAX_ROWS + 1)


def test_same_random_seed_gives_the_same_data():
    def names():
        with SessionLocal() as db:
            return db.scalars(
                select(Customer.first_name + " " + Customer.last_name).order_by(
                    Customer.id
                )
            ).all()

    run_seed(customers=10, random_seed=3, photos=False)
    first = names()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE customers RESTART IDENTITY CASCADE"))
    run_seed(customers=10, random_seed=3, photos=False)
    assert len(first) == 10
    assert names() == first


def test_seeded_data_works_through_the_api(api):
    run_seed(random_seed=11)

    # Every list and report endpoint accepts the data.
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if (
            dependant is None
            or "GET" not in route.methods
            or "{" in route.path
            or any(p.required for p in get_flat_dependant(dependant).query_params)
        ):
            continue
        assert api.get(route.path).status_code == 200, route.path

    # Payments never exceed what is owed.
    for inv in ok(api.get("/invoices", params={"limit": 500})):
        assert Decimal(inv["amount_paid"]) <= Decimal(inv["total"])

    # Every property has its own address and map coordinates.
    with SessionLocal() as db:
        props = db.scalars(select(Property)).all()
        addresses = {(p.street, p.street2, p.city, p.postal_code) for p in props}
        assert len(addresses) == len(props)
        assert all(p.latitude is not None and p.longitude is not None for p in props)
        assert all(
            44.2 < p.latitude < 44.8 and -73.3 < p.longitude < -72.9 for p in props
        )

        # Photos point at real files.
        photos = db.scalars(select(PropertyPhoto)).all()
        assert photos
        assert all(storage.photo_path(p.file_path).is_file() for p in photos)

        # The newest storm's finished work is left to invoice.
        unbilled = db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.status == JobStatus.completed,
                Job.items.any(),
                ~select(InvoiceItem.id).where(InvoiceItem.job_id == Job.id).exists(),
            )
        )
    assert unbilled
    # Every job has a type, and typed jobs carry their own details.
    jobs = ok(api.get("/jobs", params={"limit": 500}))
    types = {j["job_type"] for j in jobs}
    assert "snow" in types and len(types) > 2, types
    with SessionLocal() as db:
        for job in db.scalars(select(Job)):
            assert (job.snow is not None) == (job.job_type == JobType.snow)
            assert (job.excavation is not None) == (job.job_type == JobType.excavation)
            assert (job.retaining_wall is not None) == (
                job.job_type == JobType.retaining_wall
            )

    photo = photos[0]
    r = api.get(f"/photos/{photo.id}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
