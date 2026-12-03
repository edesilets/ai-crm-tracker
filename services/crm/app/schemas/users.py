from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, field_validator

from .common import OptStr100, ORMModel, PatchModel, Str200

Password = Annotated[str, Field(min_length=10, max_length=200)]


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    token_name: OptStr100 = Field(
        default=None, description='Label for this login, e.g. "Truck 1 phone"'
    )


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: Str200
    password: Password
    is_admin: bool = False

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class UserUpdate(PatchModel):
    NOT_NULL = ("full_name", "is_admin", "is_active")

    full_name: Str200 | None = None
    is_admin: bool | None = None
    is_active: bool | None = None
    password: Password | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: Password


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    is_admin: bool
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime
