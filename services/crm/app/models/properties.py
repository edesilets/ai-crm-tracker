import builtins
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..addresses import address_key
from ..db import Base, TimestampMixin, enum_column
from .enums import (
    Difficulty,
    PhotoCategory,
    PropertyStatus,
    PropertyType,
    SizeCategory,
    SurfaceType,
)

if TYPE_CHECKING:
    from .agreements import Agreement
    from .customers import Customer
    from .users import User


class Property(TimestampMixin, Base):
    """A service location with its own operational profile.

    Each address is one property: address_key (the normalized address) is unique.
    Every property has map coordinates for route planning.
    """

    __tablename__ = "properties"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint(
            "driveway_length_ft IS NULL OR driveway_length_ft >= 0",
            name="driveway_length_not_negative",
        ),
        CheckConstraint(
            "estimated_service_minutes IS NULL OR estimated_service_minutes >= 0",
            name="service_minutes_not_negative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    # Normalized street|street2|city|state|ZIP, set from the address on every save.
    address_key: Mapped[str] = mapped_column(String(800), unique=True)
    name: Mapped[str] = mapped_column(String(200))  # e.g. "Home", "Main St lot"
    status: Mapped[PropertyStatus] = mapped_column(
        enum_column(PropertyStatus, "property_status"),
        server_default=PropertyStatus.active.value,
        index=True,
    )
    property_type: Mapped[PropertyType] = mapped_column(
        enum_column(PropertyType, "property_type"),
        server_default=PropertyType.residential.value,
    )
    street: Mapped[str] = mapped_column(String(255))
    street2: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str] = mapped_column(String(100), index=True)
    state: Mapped[str] = mapped_column(String(100))
    postal_code: Mapped[str] = mapped_column(String(20), index=True)
    latitude: Mapped[float]
    longitude: Mapped[float]

    driveway_length_ft: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    driveway_surface: Mapped[SurfaceType | None] = mapped_column(
        enum_column(SurfaceType, "driveway_surface")
    )
    size_category: Mapped[SizeCategory | None] = mapped_column(
        enum_column(SizeCategory, "size_category")
    )
    service_difficulty: Mapped[Difficulty | None] = mapped_column(
        enum_column(Difficulty, "service_difficulty")
    )
    estimated_service_minutes: Mapped[int | None] = mapped_column(Integer)

    access_instructions: Mapped[str | None] = mapped_column(Text)
    parking_restrictions: Mapped[str | None] = mapped_column(Text)
    snow_storage_locations: Mapped[str | None] = mapped_column(Text)
    hazards: Mapped[str | None] = mapped_column(Text)  # obstacles and hazards
    special_instructions: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    customer: Mapped["Customer"] = relationship(back_populates="properties")
    agreements: Mapped[list["Agreement"]] = relationship(back_populates="property")
    photos: Mapped[list["PropertyPhoto"]] = relationship(back_populates="property")

    def refresh_address_key(self) -> None:
        self.address_key = address_key(
            self.street, self.street2, self.city, self.state, self.postal_code
        )


@event.listens_for(Property, "before_insert")
@event.listens_for(Property, "before_update")
def _set_address_key(_mapper, _connection, prop: Property) -> None:
    prop.refresh_address_key()


class PropertyPhoto(TimestampMixin, Base):
    """Metadata for a photo. The file itself lives in PHOTO_DIR."""

    __tablename__ = "property_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    category: Mapped[PhotoCategory] = mapped_column(
        enum_column(PhotoCategory, "photo_category"),
        server_default=PhotoCategory.general.value,
    )
    caption: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # Path relative to PHOTO_DIR, e.g. "property-12/3f2a....jpg".
    file_path: Mapped[str] = mapped_column(String(500), unique=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    property: Mapped[Property] = relationship(back_populates="photos")
    uploaded_by: Mapped["User | None"] = relationship()

    @builtins.property
    def file_url(self) -> str:
        return f"/photos/{self.id}/file"
