from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session  # noqa: F401  (re-exported as a dependency)
from app.models import Masjid, MasjidOrganiser, User
from app.security import InvalidToken, fingerprint_matches, read_token
from app.services.google_places import GooglePlacesService
from app.services.nominatim import NominatimService
from app.services.overpass import OverpassService
from app.services.throttle import AttemptLimiter


@lru_cache
def get_overpass() -> OverpassService:
    return OverpassService(get_settings())


@lru_cache
def get_google_places() -> GooglePlacesService:
    return GooglePlacesService(get_settings())


@lru_cache
def get_nominatim() -> NominatimService:
    return NominatimService(get_settings())


@lru_cache
def get_login_limiters() -> tuple[AttemptLimiter, AttemptLimiter]:
    """(per client + email, per client) failed-login counters."""
    s = get_settings()
    return (
        AttemptLimiter(s.login_max_failures, s.login_window_seconds),
        AttemptLimiter(s.login_max_failures_per_ip, s.login_window_seconds),
    )


_bearer = HTTPBearer(auto_error=False)
_UNAUTHENTICATED = {"WWW-Authenticate": "Bearer"}


async def user_from_token(session: AsyncSession, token: str, kind: str) -> User:
    """Loads the account a token was issued to; it must still be active with an unchanged password."""
    try:
        user_id, fingerprint = read_token(token, kind)
    except InvalidToken:
        raise HTTPException(status_code=401, detail="Invalid or expired session", headers=_UNAUTHENTICATED) from None
    user = await session.get(User, user_id)
    if user is None or not user.is_active or not fingerprint_matches(user, fingerprint):
        raise HTTPException(status_code=401, detail="Invalid or expired session", headers=_UNAUTHENTICATED)
    return user


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated", headers=_UNAUTHENTICATED)
    return await user_from_token(session, credentials.credentials, "access")


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_superadmin(user: CurrentUser) -> User:
    if user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Superadmin access required")
    return user


SuperAdmin = Annotated[User, Depends(require_superadmin)]


async def get_managed_masjid(
    masjid_id: int, user: CurrentUser, session: Annotated[AsyncSession, Depends(get_session)]
) -> Masjid:
    """The masjid the caller may edit. Organisers get 403 for any masjid they are not assigned to,
    whether or not it exists, so the response does not reveal which ids are real."""
    if user.role != "superadmin":
        assigned = await session.scalar(
            select(MasjidOrganiser.masjid_id).where(
                MasjidOrganiser.user_id == user.id, MasjidOrganiser.masjid_id == masjid_id
            )
        )
        if assigned is None:
            raise HTTPException(status_code=403, detail="You can only manage masjids assigned to you")
    masjid = await session.get(Masjid, masjid_id)
    if masjid is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    return masjid


ManagedMasjid = Annotated[Masjid, Depends(get_managed_masjid)]


async def no_store(response: Response) -> None:
    """Admin responses carry account data and must never be kept by browsers or proxies."""
    response.headers["Cache-Control"] = "no-store"
