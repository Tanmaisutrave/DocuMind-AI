"""Authentication endpoints: register, login, current user profile, and logout."""

from fastapi import APIRouter, Depends, Request, Response, status
from pymongo.asynchronous.database import AsyncDatabase
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import extract_token_and_payload, get_current_user
from app.core.security import generate_csrf_token
from app.database.connection import get_optional_mysql_db
from app.database.mongo import get_mongo_database
from app.schemas.auth import (
    AuthenticatedUser,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    mysql_db: Session | None = Depends(get_optional_mysql_db),
) -> UserResponse:
    """Validate input, hash password with Argon2, and persist authoritative MongoDB user."""
    user = await register_user(
        mongo_db=mongo_db,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        mysql_db=mysql_db,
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
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
) -> AuthTokenResponse:
    """Authenticate credentials against MongoDB, set HttpOnly + CSRF cookies, and return bearer JWT."""
    client_ip = request.client.host if request.client else "unknown"
    user, access_token = await authenticate_user(
        mongo_db=mongo_db,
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
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> UserResponse:
    """Return safe profile data for the currently authenticated MongoDB user."""
    return UserResponse.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update authenticated user profile",
)
async def patch_current_user(
    payload: UserUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    mysql_db: Session | None = Depends(get_optional_mysql_db),
) -> UserResponse:
    """Update editable profile fields in MongoDB and sync transitional MySQL mirror."""
    updated = await update_user_profile(
        mongo_db=mongo_db,
        user_id=current_user.id,
        full_name=payload.full_name,
        email=payload.email,
        mysql_db=mysql_db,
    )
    return UserResponse.model_validate(updated)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke active JWT and clear auth cookies",
)
async def logout(
    request: Request,
    response: Response,
    mongo_db: AsyncDatabase = Depends(get_mongo_database),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> LogoutResponse:
    """Revoke the current JWT jti in MongoDB and clear browser authentication cookies."""
    _ = current_user
    _token, payload, _used_cookie = extract_token_and_payload(request)
    await revoke_token(mongo_db, payload)
    _clear_auth_cookies(response)
    return LogoutResponse(
        success=True,
        message="Signed out successfully and revoked active session token.",
    )
