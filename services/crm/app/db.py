import enum
from collections.abc import Iterator
from datetime import date, datetime

from sqlalchemy import DateTime, Enum, MetaData, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import DATABASE_URL, LOCAL_TIMEZONE

# The session time zone makes CURRENT_DATE (used for overdue invoices etc.)
# follow the business's local date rather than UTC.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"options": f"-c timezone={LOCAL_TIMEZONE.key}"},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

# Predictable constraint names make Alembic migrations stable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def enum_column(enum_cls: type[enum.Enum], name: str) -> Enum:
    """Stored as VARCHAR + CHECK constraint (easier to migrate than a PG enum)."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=30,
        values_callable=lambda e: [m.value for m in e],
    )


def today() -> date:
    """Today's date in the business time zone."""
    return datetime.now(LOCAL_TIMEZONE).date()


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
