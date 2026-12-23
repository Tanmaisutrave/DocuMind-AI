"""Authentication endpoints: register, login, current user profile, and logout."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import extract_token_and_payload, get_current_user
from app.core.security import generate_csrf_token
from app.database.connection import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    LogoutResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    UserUpdateRequest,
)
from app.services.auth_service import (
    authenticate_user,
    register_user,
    revoke_token,
    update_user_profile,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_auth_cookies(response: Response, access_token: str) -> None:
    is_prod = settings.ENVIRONMENT == "production"
    max_age = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    csrf_token = generate_csrf_token()

    response.set_cookie(
        key=settings.AUTH_COOKIE_NAME,
        value=access_token,
        max_age=max_age,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=is_prod,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key=settings.AUTH_COOKIE_NAME, path="/")
    response.delete_cookie(key=settings.CSRF_COOKIE_NAME, path="/")


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
async def register(
    payload: UserRegisterRequest,
    db: Session = Depends(get_db),
) -> UserResponse:
    """Validate input, hash password with Argon2, and create user."""
    user = register_user(
        db=db,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
    )
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    summary="Authenticate user and issue JWT",
)
async def login(
    payload: UserLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Authenticate credentials, set HttpOnly + CSRF cookies, and return bearer token."""
    client_ip = request.client.host if request.client else "unknown"
    user, access_token = authenticate_user(
        db=db,
        email=payload.email,
        password=payload.password,
        client_ip=client_ip,
    )
    _set_auth_cookies(response, access_token)
    return AuthTokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get authenticated user profile",
)
async def read_current_user(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return safe profile data for the currently authenticated user."""
    return UserResponse.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update authenticated user profile",
)
async def patch_current_user(
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Update editable profile fields for the authenticated user."""
    updated = update_user_profile(db=db, user=current_user, full_name=payload.full_name)
    return UserResponse.model_validate(updated)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke active JWT and clear auth cookies",
)
async def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LogoutResponse:
    """Revoke the current JWT jti in DB and clear browser authentication cookies."""
    _ = current_user  # Ensures valid authenticated session + CSRF verification
    _token, payload, _used_cookie = extract_token_and_payload(request)
    revoke_token(db, payload)
    _clear_auth_cookies(response)
    return LogoutResponse(
        success=True,
        message="Signed out successfully and revoked active session token.",
    )
