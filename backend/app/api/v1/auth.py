import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import (
    CurrentUser,
    add_refresh_session,
    create_access_token,
    hash_password,
    hash_refresh_token,
    password_hasher,
    verify_password,
)
from app.db.session import get_db
from app.models import (
    Notification,
    NotificationPreference,
    PerformanceTest,
    RefreshSession,
    User,
    Website,
)
from app.models.enums import NotificationChannel

router = APIRouter(prefix="/auth", tags=["authentication"])
REFRESH_COOKIE = "pulsewatch_refresh"
LEGACY_OWNER_EMAIL = "local-preview@pulsewatch.invalid"
DUMMY_PASSWORD_HASH = password_hasher.hash("invalid-user-password-not-secret")


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class UserRead(BaseModel):
    id: UUID
    email: str
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        httponly=True,
        secure=settings.refresh_cookie_secure or settings.app_env == "production",
        samesite="lax",
        path="/api/v1/auth",
        max_age=settings.refresh_token_days * 24 * 60 * 60,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path="/api/v1/auth",
        secure=settings.refresh_cookie_secure or settings.app_env == "production",
        httponly=True,
        samesite="lax",
    )


def _new_auth_response(response: Response, db: Session, user: User, settings: Settings):
    refresh_token = add_refresh_session(db, user, settings)
    db.commit()
    _set_refresh_cookie(response, refresh_token, settings)
    return AuthResponse(
        access_token=create_access_token(user, settings),
        user=UserRead(id=user.id, email=user.email, created_at=user.created_at),
    )


def _check_origin(origin: str | None, settings: Settings) -> None:
    if origin is not None and origin not in settings.cors_origins:
        raise HTTPException(403, "This browser origin is not allowed")


def _transfer_legacy_workspace(db: Session, new_owner: User) -> None:
    existing_count = db.scalar(select(func.count(User.id))) or 0
    legacy = db.scalar(select(User).where(User.email == LEGACY_OWNER_EMAIL))
    if existing_count != 2 or legacy is None:
        return
    db.execute(update(Website).where(Website.owner_id == legacy.id).values(owner_id=new_owner.id))
    db.execute(
        update(PerformanceTest)
        .where(PerformanceTest.requested_by_user_id == legacy.id)
        .values(requested_by_user_id=new_owner.id)
    )
    db.execute(
        update(Notification).where(Notification.user_id == legacy.id).values(user_id=new_owner.id)
    )
    db.execute(
        update(NotificationPreference)
        .where(NotificationPreference.user_id == legacy.id)
        .values(user_id=new_owner.id)
    )
    db.delete(legacy)


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(
    payload: Credentials,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    email = str(payload.email).strip().lower()
    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
        _transfer_legacy_workspace(db, user)
        db.add_all(
            [
                NotificationPreference(
                    user_id=user.id, channel=NotificationChannel.IN_APP, enabled=True
                ),
                NotificationPreference(
                    user_id=user.id, channel=NotificationChannel.EMAIL, enabled=False
                ),
            ]
        )
        db.flush()
        result = _new_auth_response(response, db, user, settings)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from exc
    return result


@router.post("/login", response_model=AuthResponse)
def login(
    payload: Credentials,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    user = db.scalar(select(User).where(User.email == str(payload.email).strip().lower()))
    valid = verify_password(payload.password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not user or not user.is_active or not valid:
        raise HTTPException(401, "Email or password is incorrect")
    return _new_auth_response(response, db, user, settings)


@router.post("/local", response_model=AuthResponse)
def local_session(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),  # noqa: B008
    origin: str | None = Header(default=None),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    """Start the local single-user workspace without a sign-in screen."""
    if settings.app_env != "development":
        raise HTTPException(404, "Local workspace sessions are only available in development")
    _check_origin(origin, settings)
    existing_users = db.scalars(
        select(User)
        .where(User.is_active.is_(True), User.email != LEGACY_OWNER_EMAIL)
        .order_by(User.created_at)
        .limit(2)
    ).all()
    if len(existing_users) == 1:
        user = existing_users[0]
    else:
        user = db.scalar(select(User).where(User.email == LEGACY_OWNER_EMAIL).with_for_update())
    if user is None:
        user = User(
            email=LEGACY_OWNER_EMAIL,
            password_hash=password_hasher.hash(secrets.token_urlsafe(32)),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    if not user.is_active:
        raise HTTPException(503, "The local workspace account is unavailable")
    if refresh_token:
        previous_session = db.scalar(
            select(RefreshSession)
            .where(RefreshSession.token_hash == hash_refresh_token(refresh_token))
            .with_for_update()
        )
        if previous_session and previous_session.revoked_at is None:
            previous_session.revoked_at = datetime.now(UTC)
            previous_session.last_used_at = datetime.now(UTC)
    return _new_auth_response(response, db, user, settings)


@router.post("/refresh", response_model=AuthResponse)
def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),  # noqa: B008
    origin: str | None = Header(default=None),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    _check_origin(origin, settings)
    if not refresh_token:
        _clear_refresh_cookie(response, settings)
        raise HTTPException(401, "Refresh session is unavailable")
    session = db.scalar(
        select(RefreshSession)
        .where(RefreshSession.token_hash == hash_refresh_token(refresh_token))
        .with_for_update()
    )
    now = datetime.now(UTC)
    if session is None:
        _clear_refresh_cookie(response, settings)
        raise HTTPException(401, "Refresh session is invalid")
    if session.revoked_at is not None:
        db.execute(
            update(RefreshSession)
            .where(RefreshSession.user_id == session.user_id, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        db.commit()
        _clear_refresh_cookie(response, settings)
        raise HTTPException(401, "Refresh session reuse detected; sign in again")
    if session.expires_at <= now:
        session.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response, settings)
        raise HTTPException(401, "Refresh session expired")
    user = db.scalar(select(User).where(User.id == session.user_id, User.is_active.is_(True)))
    if user is None:
        session.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response, settings)
        raise HTTPException(401, "Account is unavailable")
    session.revoked_at = now
    session.last_used_at = now
    return _new_auth_response(response, db, user, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),  # noqa: B008
    origin: str | None = Header(default=None),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    _check_origin(origin, settings)
    if refresh_token:
        session = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == hash_refresh_token(refresh_token)
            )
        )
        if session and session.revoked_at is None:
            session.revoked_at = datetime.now(UTC)
            db.commit()
    _clear_refresh_cookie(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserRead)
def me(user: CurrentUser) -> UserRead:
    return UserRead(id=user.id, email=user.email, created_at=user.created_at)
