from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field

from ..models.enums import (
    Difficulty,
    PhotoCategory,
    PropertyStatus,
    PropertyType,
    SizeCategory,
    SurfaceType,
)
from .common import OptStr200, OptStr255, ORMModel, PatchModel, Str100, Str200

Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
PostalCode = Annotated[str, Field(min_length=1, max_length=20)]


class AddressFields(BaseModel):
    street: Annotated[str, Field(min_length=1, max_length=255)]
    street2: OptStr255 = Field(default=None, description="Apartment, suite or unit")
    city: Str100
    state: Str100
    postal_code: PostalCode


class PropertyFields(AddressFields):
    name: Str200 = Field(description='e.g. "Home" or "Main St lot"')
    status: PropertyStatus = PropertyStatus.active
    property_type: PropertyType = PropertyType.residential
    latitude: Latitude = Field(description="Map location, for route planning")
    longitude: Longitude
    driveway_length_ft: Annotated[
        Decimal | None, Field(default=None, ge=0, max_digits=8, decimal_places=1)
    ]
    driveway_surface: SurfaceType | None = None
    size_category: SizeCategory | None = None
    service_difficulty: Difficulty | None = None
    estimated_service_minutes: Annotated[int | None, Field(default=None, ge=0)]
    access_instructions: str | None = None
    parking_restrictions: str | None = None
    snow_storage_locations: str | None = None
    hazards: str | None = Field(default=None, description="Obstacles and hazards")
    special_instructions: str | None = None
    notes: str | None = None


class PropertyCreate(PropertyFields):
    customer_id: int


class PropertyUpdate(PatchModel):
    NOT_NULL = (
        "name",
        "status",
        "property_type",
        "street",
        "city",
        "state",
        "postal_code",
        "latitude",
        "longitude",
    )

    name: Str200 | None = None
    status: PropertyStatus | None = None
    property_type: PropertyType | None = None
    street: Annotated[str | None, Field(default=None, min_length=1, max_length=255)]
    street2: OptStr255 = None
    city: Str100 | None = None
    state: Str100 | None = None
    postal_code: PostalCode | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    driveway_length_ft: Annotated[
        Decimal | None, Field(default=None, ge=0, max_digits=8, decimal_places=1)
    ]
    driveway_surface: SurfaceType | None = None
    size_category: SizeCategory | None = None
    service_difficulty: Difficulty | None = None
    estimated_service_minutes: Annotated[int | None, Field(default=None, ge=0)]
    access_instructions: str | None = None
    parking_restrictions: str | None = None
    snow_storage_locations: str | None = None
    hazards: str | None = None
    special_instructions: str | None = None
    notes: str | None = None


class PropertyOut(ORMModel, PropertyFields):
    id: int
    customer_id: int
    created_at: datetime
    updated_at: datetime


# ---------- photos ----------


class PhotoUpdate(PatchModel):
    NOT_NULL = ("category",)

    category: PhotoCategory | None = None
    caption: OptStr200 = None
    description: str | None = None
    taken_at: AwareDatetime | None = None
    job_id: int | None = None


class PhotoOut(ORMModel):
    id: int
    property_id: int
    job_id: int | None
    category: PhotoCategory
    caption: str | None
    description: str | None
    original_filename: str
    content_type: str
    size_bytes: int
    taken_at: datetime | None
    uploaded_by_id: int | None
    created_at: datetime = Field(description="Upload time")
    file_url: str
