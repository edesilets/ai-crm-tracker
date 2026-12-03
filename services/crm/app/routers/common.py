"""Helpers shared by the routers."""

from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import LOCAL_TIMEZONE

Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]


def get_or_404[T](
    db: Session, model: type[T], obj_id: int, name: str | None = None
) -> T:
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"{name or model.__name__} not found"
        )
    return obj


def require_exists[T](db: Session, model: type[T], obj_id: int, name: str) -> T:
    """Like get_or_404, but for an ID given in a request body (422, not 404)."""
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name} not found")
    return obj


def apply_patch(obj: object, data: BaseModel, exclude: set[str] | None = None) -> dict:
    changes = data.model_dump(exclude_unset=True, exclude=exclude)
    for field, value in changes.items():
        setattr(obj, field, value)
    return changes


def conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


def unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)


def day_start(day: date) -> datetime:
    """Midnight at the start of a local business day."""
    return datetime.combine(day, time.min, tzinfo=LOCAL_TIMEZONE)


def day_end(day: date) -> datetime:
    """Midnight at the end of a local business day (exclusive bound)."""
    return day_start(day + timedelta(days=1))
