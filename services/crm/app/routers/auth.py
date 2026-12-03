from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ApiToken, User
from ..schemas.users import (
    LoginIn,
    PasswordChange,
    TokenOut,
    UserCreate,
    UserOut,
    UserUpdate,
)
from ..security import (
    check_login,
    current_token,
    current_user,
    hash_password,
    issue_token,
    require_admin,
    verify_password,
)
from .common import apply_patch, conflict, get_or_404

# Login is the only route that doesn't need a token.
public = APIRouter(prefix="/auth", tags=["auth"])
router = APIRouter(tags=["auth"])


@public.post("/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    """Exchange email + password for a token. Send it as `Authorization: Bearer`."""
    user = check_login(db, data.email, data.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    raw, token = issue_token(db, user, data.token_name)
    user.last_login_at = datetime.now(UTC)
    db.commit()
    return TokenOut(access_token=raw, expires_at=token.expires_at)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: ApiToken = Depends(current_token), db: Session = Depends(get_db)):
    """Revoke the token used for this request."""
    token = db.merge(token)
    token.revoked_at = datetime.now(UTC)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    data: PasswordChange,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Change your own password. Signs out your other sessions."""
    user = db.merge(user)
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong")
    user.password_hash = hash_password(data.new_password)
    _revoke_all(db, user.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _revoke_all(db: Session, user_id: int) -> None:
    now = datetime.now(UTC)
    for t in db.scalars(
        select(ApiToken).where(
            ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None)
        )
    ):
        t.revoked_at = now


# ---------- user admin ----------


@router.get(
    "/users", response_model=list[UserOut], dependencies=[Depends(require_admin)]
)
def list_users(db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.full_name)).all()


@router.post(
    "/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
def create_user(data: UserCreate, db: Session = Depends(get_db)):
    user = User(
        email=data.email,
        full_name=data.full_name,
        is_admin=data.is_admin,
        password_hash=hash_password(data.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("A user with that email already exists") from exc
    db.refresh(user)
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Rename, change role, deactivate, or reset the password of a user."""
    user = get_or_404(db, User, user_id, "User")
    if user.id == admin.id and (data.is_admin is False or data.is_active is False):
        raise conflict("You can't remove your own admin access or deactivate yourself")
    apply_patch(user, data, exclude={"password"})
    if data.password:
        user.password_hash = hash_password(data.password)
    if data.password or data.is_active is False:
        _revoke_all(db, user.id)
    db.commit()
    db.refresh(user)
    return user
