from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from pydantic import AwareDatetime
from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from .. import storage
from ..addresses import address_key
from ..db import get_db
from ..models import (
    Agreement,
    Customer,
    Invoice,
    Job,
    PhotoCategory,
    Property,
    PropertyPhoto,
    PropertyStatus,
    PropertyType,
    Quote,
    User,
)
from ..schemas.properties import (
    AddressFields,
    PhotoOut,
    PhotoUpdate,
    PropertyCreate,
    PropertyOut,
    PropertyUpdate,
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

router = APIRouter(tags=["properties"])


# ---------- properties ----------


@router.get("/properties", response_model=list[PropertyOut])
def list_properties(
    q: str | None = Query(None, description="Name, street, city or ZIP"),
    customer_id: int | None = None,
    city: str | None = None,
    postal_code: str | None = None,
    status_: PropertyStatus | None = Query(None, alias="status"),
    property_type: PropertyType | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    stmt = select(Property).order_by(Property.city, Property.street, Property.id)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Property.name.ilike(pattern),
                Property.street.ilike(pattern),
                Property.city.ilike(pattern),
                Property.postal_code.ilike(pattern),
            )
        )
    if customer_id is not None:
        stmt = stmt.where(Property.customer_id == customer_id)
    if city:
        stmt = stmt.where(Property.city.ilike(city.strip()))
    if postal_code:
        stmt = stmt.where(Property.postal_code.startswith(postal_code.strip()))
    if status_ is not None:
        stmt = stmt.where(Property.status == status_)
    if property_type is not None:
        stmt = stmt.where(Property.property_type == property_type)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


def _find_by_address(db: Session, address: AddressFields) -> Property | None:
    key = address_key(
        address.street,
        address.street2,
        address.city,
        address.state,
        address.postal_code,
    )
    return db.scalar(select(Property).where(Property.address_key == key))


def _check_address_free(db: Session, prop: Property) -> None:
    """409 if another property already has this address."""
    prop.refresh_address_key()
    other = db.scalar(
        select(Property.id).where(
            Property.address_key == prop.address_key, Property.id != prop.id
        )
    )
    if other is not None:
        raise conflict(f"Property {other} already has this address")


@router.get("/properties/by-address", response_model=PropertyOut)
def get_property_by_address(
    address: AddressFields = Depends(), db: Session = Depends(get_db)
):
    """Find the property at an address (spelling and abbreviations are ignored).

    404 if there is none. Use it before creating a property.
    """
    prop = _find_by_address(db, address)
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No property at this address")
    return prop


@router.post(
    "/properties", response_model=PropertyOut, status_code=status.HTTP_201_CREATED
)
def create_property(data: PropertyCreate, db: Session = Depends(get_db)):
    """Add a property. 409 if one already exists at the address."""
    require_exists(db, Customer, data.customer_id, "Customer")
    prop = Property(**data.model_dump())
    _check_address_free(db, prop)
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return prop


@router.get("/properties/{property_id}", response_model=PropertyOut)
def get_property(property_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, Property, property_id)


@router.patch("/properties/{property_id}", response_model=PropertyOut)
def update_property(
    property_id: int, data: PropertyUpdate, db: Session = Depends(get_db)
):
    prop = get_or_404(db, Property, property_id)
    with db.no_autoflush:
        apply_patch(prop, data)
        _check_address_free(db, prop)
    db.commit()
    db.refresh(prop)
    return prop


@router.delete("/properties/{property_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_property(property_id: int, db: Session = Depends(get_db)):
    """Only properties with no history can be deleted; otherwise mark inactive."""
    prop = get_or_404(db, Property, property_id)
    in_use = db.scalar(
        select(
            exists().where(Quote.property_id == property_id)
            | exists().where(Agreement.property_id == property_id)
            | exists().where(Job.property_id == property_id)
            | exists().where(Invoice.property_id == property_id)
            | exists().where(PropertyPhoto.property_id == property_id)
        )
    )
    if in_use:
        raise conflict("Property has history; set its status to inactive instead")
    db.delete(prop)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- photos ----------


@router.get("/properties/{property_id}/photos", response_model=list[PhotoOut])
def list_property_photos(
    property_id: int,
    category: PhotoCategory | None = None,
    db: Session = Depends(get_db),
):
    get_or_404(db, Property, property_id)
    return _photo_query(property_id=property_id, category=category, db=db)


@router.get("/photos", response_model=list[PhotoOut])
def list_photos(
    customer_id: int | None = None,
    job_id: int | None = None,
    category: PhotoCategory | None = None,
    limit: Limit = 200,
    offset: Offset = 0,
    db: Session = Depends(get_db),
):
    return _photo_query(
        customer_id=customer_id,
        job_id=job_id,
        category=category,
        limit=limit,
        offset=offset,
        db=db,
    )


def _photo_query(
    db: Session,
    property_id: int | None = None,
    customer_id: int | None = None,
    job_id: int | None = None,
    category: PhotoCategory | None = None,
    limit: int = 500,
    offset: int = 0,
):
    stmt = select(PropertyPhoto).order_by(
        PropertyPhoto.taken_at.desc().nulls_last(), PropertyPhoto.id.desc()
    )
    if property_id is not None:
        stmt = stmt.where(PropertyPhoto.property_id == property_id)
    if customer_id is not None:
        stmt = stmt.where(
            PropertyPhoto.property_id.in_(
                select(Property.id).where(Property.customer_id == customer_id)
            )
        )
    if job_id is not None:
        stmt = stmt.where(PropertyPhoto.job_id == job_id)
    if category is not None:
        stmt = stmt.where(PropertyPhoto.category == category)
    return db.scalars(stmt.limit(limit).offset(offset)).all()


def _check_photo_job(db: Session, property_id: int, job_id: int | None) -> None:
    if job_id is None:
        return
    job = require_exists(db, Job, job_id, "Job")
    if job.property_id != property_id:
        raise unprocessable("Job is for a different property")


@router.post(
    "/properties/{property_id}/photos",
    response_model=PhotoOut,
    status_code=status.HTTP_201_CREATED,
)
def upload_photo(
    property_id: int,
    file: UploadFile = File(...),
    category: PhotoCategory = Form(PhotoCategory.general),
    caption: str | None = Form(None, max_length=200),
    description: str | None = Form(None),
    taken_at: AwareDatetime | None = Form(
        None, description="Default: read from the photo's camera data, if present"
    ),
    job_id: int | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Upload one photo (multipart form). JPEG, PNG, WebP, GIF or TIFF."""
    get_or_404(db, Property, property_id)
    _check_photo_job(db, property_id, job_id)
    try:
        saved = storage.save_photo(property_id, file.file)
    except storage.PhotoError as exc:
        raise unprocessable(str(exc)) from exc

    photo = PropertyPhoto(
        property_id=property_id,
        job_id=job_id,
        category=category,
        caption=caption,
        description=description,
        file_path=saved.relative_path,
        original_filename=(file.filename or "upload")[:255],
        content_type=saved.content_type,
        size_bytes=saved.size_bytes,
        taken_at=taken_at or saved.taken_at,
        uploaded_by_id=user.id,
    )
    db.add(photo)
    try:
        db.commit()
    except Exception:
        storage.delete_photo(saved.relative_path)  # don't leave an orphan file
        raise
    db.refresh(photo)
    return photo


@router.get("/photos/{photo_id}", response_model=PhotoOut)
def get_photo(photo_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, PropertyPhoto, photo_id, "Photo")


@router.get("/photos/{photo_id}/file", response_class=FileResponse)
def download_photo(photo_id: int, db: Session = Depends(get_db)):
    photo = get_or_404(db, PropertyPhoto, photo_id, "Photo")
    path = storage.photo_path(photo.file_path)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo file is missing")
    return FileResponse(
        path, media_type=photo.content_type, filename=photo.original_filename
    )


@router.patch("/photos/{photo_id}", response_model=PhotoOut)
def update_photo(photo_id: int, data: PhotoUpdate, db: Session = Depends(get_db)):
    photo = get_or_404(db, PropertyPhoto, photo_id, "Photo")
    if "job_id" in data.model_fields_set:
        _check_photo_job(db, photo.property_id, data.job_id)
    apply_patch(photo, data)
    db.commit()
    db.refresh(photo)
    return photo


@router.delete("/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_photo(photo_id: int, db: Session = Depends(get_db)):
    photo = get_or_404(db, PropertyPhoto, photo_id, "Photo")
    path = photo.file_path
    db.delete(photo)
    db.commit()
    storage.delete_photo(path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
