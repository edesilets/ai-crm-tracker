"""Test fixtures.

The tests need a throwaway PostgreSQL database. Point TEST_DATABASE_URL at it:

    TEST_DATABASE_URL=postgresql+psycopg://app:pw@localhost:5432/crm_test pytest

The schema in that database is dropped and rebuilt from the migrations.
"""

import importlib.util
import itertools
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.exit("Set TEST_DATABASE_URL to a throwaway PostgreSQL database", 2)

CRM_DIR = Path(__file__).resolve().parents[1]
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("LOCAL_TIMEZONE", "America/New_York")
os.environ["PHOTO_DIR"] = os.environ.get(
    "TEST_PHOTO_DIR", str(Path(os.environ.get("TMPDIR", "/tmp")) / "crm-test-photos")
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "correct horse battery"


def _default_services() -> list[dict]:
    """The starter services the initial migration inserts."""
    (path,) = (CRM_DIR / "migrations" / "versions").glob("*_initial_schema.py")
    spec = importlib.util.spec_from_file_location("initial_schema", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DEFAULT_SERVICES


@pytest.fixture(scope="session", autouse=True)
def schema():
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    cfg = Config(str(CRM_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(CRM_DIR / "migrations"))
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        tables = conn.scalars(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'alembic_version'"
            )
        ).all()
    return tables


@pytest.fixture(scope="session")
def password_hash() -> str:
    return hash_password(PASSWORD)  # scrypt is slow on purpose; hash once


@pytest.fixture(autouse=True)
def clean_db(schema, password_hash, tmp_path, monkeypatch):
    """Empty every table, re-add the starter services and an admin user."""
    from app import config, storage

    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    monkeypatch.setattr(config, "PHOTO_DIR", photo_dir)
    monkeypatch.setattr(storage, "PHOTO_DIR", photo_dir, raising=False)

    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(schema)} RESTART IDENTITY CASCADE"))
        conn.execute(text("ALTER SEQUENCE invoice_number_seq RESTART 1001"))
    with SessionLocal() as db:
        from app.models import Service

        db.add_all(Service(**s) for s in _default_services())
        db.add(
            User(
                email="admin@example.com",
                full_name="Admin",
                is_admin=True,
                password_hash=password_hash,
            )
        )
        db.commit()


@pytest.fixture
def anon() -> TestClient:
    return TestClient(app)


def login(client: TestClient, email: str, password: str = PASSWORD) -> str:
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def api(anon) -> TestClient:
    """A client logged in as the admin user."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {login(anon, 'admin@example.com')}"
    return client


def ok(response, status: int = 200) -> dict | list:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


# ---------- builders ----------


@pytest.fixture
def make_customer(api):
    def make(**fields) -> dict:
        body = {"first_name": "Pat", "last_name": "Smith"} | fields
        return ok(api.post("/customers", json=body), 201)

    return make


@pytest.fixture
def make_property(api, make_customer):
    """Each property gets its own street number, since addresses are unique."""
    numbers = itertools.count(12)

    def make(customer_id: int | None = None, **fields) -> dict:
        if customer_id is None:
            customer_id = make_customer()["id"]
        body = {
            "customer_id": customer_id,
            "name": "Home",
            "street": f"{next(numbers)} Birch Rd",
            "city": "Burlington",
            "state": "VT",
            "postal_code": "05401",
            "latitude": 44.47,
            "longitude": -73.21,
        } | fields
        return ok(api.post("/properties", json=body), 201)

    return make


@pytest.fixture
def services(api) -> dict[str, int]:
    """Starter service IDs by category."""
    return {s["category"]: s["id"] for s in ok(api.get("/services"))}


@pytest.fixture
def plow_agreement(api, make_property, services):
    """An active snow agreement: plowing by snowfall tier, salting at a flat rate."""

    def make(property_id: int | None = None, **fields) -> dict:
        if property_id is None:
            property_id = make_property()["id"]
        body = {
            "property_id": property_id,
            "name": "Winter 2026-27",
            "status": "active",
            "start_date": str(date.today() - timedelta(days=30)),
            "end_date": str(date.today() + timedelta(days=150)),
            "activation_depth_in": "2",
            "prices": [
                {
                    "service_id": services["snow_plowing"],
                    "tiers": [
                        {"min_depth_in": "0", "max_depth_in": "6", "rate": "45"},
                        {"min_depth_in": "6", "max_depth_in": "12", "rate": "65"},
                        {"min_depth_in": "12", "rate": "90"},
                    ],
                },
                {"service_id": services["salting"], "rate": "25"},
            ],
        } | fields
        return ok(api.post("/agreements", json=body), 201)

    return make
