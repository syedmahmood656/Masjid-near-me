"""Admin API: sign-in, and editing of the masjids a user manages (timings, Jumu'ah, Eid, photo)."""
import datetime as dt
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import (
    CurrentUser,
    ManagedMasjid,
    get_login_limiters,
    get_session,
    no_store,
    user_from_token,
)
from app.models import (
    AzaanJamaatTiming,
    EidTiming,
    JumuahTiming,
    Masjid,
    MasjidOrganiser,
    User,
)
from app.schemas import (
    AdminMasjid,
    AdminMasjidList,
    DailyTimingsIn,
    EidIn,
    JumuahIn,
    LoginIn,
    MasjidRef,
    MeOut,
    TimingsResponse,
    TokenOut,
    UserOut,
)
from app.security import DUMMY_HASH, create_token, hash_password, verify_password
from app.services.photos import InvalidPhoto, remove_photo, store_photo
from app.services.timings import build_timings, current_year, summarise_timings

log = logging.getLogger("namaz.admin")
router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(no_store)])
settings = get_settings()

REFRESH_COOKIE = "nf_refresh"

MASJID_COLUMNS = """
    m.id, m.name, m.address, m.city, m.phone, m.facilities, m.source, m.photo_url, m.updated_at,
    ST_Y(m.location::geometry) AS lat, ST_X(m.location::geometry) AS lng
"""
LIST_SQL = text(
    f"""
    SELECT {MASJID_COLUMNS}, COUNT(*) OVER () AS total
    FROM masjids m
    WHERE (CAST(:all AS boolean) OR m.id IN (SELECT masjid_id FROM masjid_organisers WHERE user_id = :uid))
      AND (CAST(:pattern AS text) IS NULL OR m.name ILIKE :pattern OR m.city ILIKE :pattern)
    ORDER BY m.name, m.id
    LIMIT :limit OFFSET :offset
    """
)
ONE_SQL = text(f"SELECT {MASJID_COLUMNS} FROM masjids m WHERE m.id = :id")


async def load_admin_masjid(session: AsyncSession, masjid_id: int) -> AdminMasjid:
    row = (await session.execute(ONE_SQL, {"id": masjid_id})).mappings().one()
    has = (await summarise_timings(session, [masjid_id]))[masjid_id][0]
    return AdminMasjid(**row, has_timings=has)


def _client_key(request: Request) -> str:
    # Nginx overwrites X-Forwarded-For with the real peer address; the API port is not published.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _set_refresh_cookie(response: Response, user: User) -> None:
    ttl = dt.timedelta(days=settings.refresh_token_days)
    response.set_cookie(
        REFRESH_COOKIE,
        create_token(user, "refresh", ttl),
        max_age=int(ttl.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/admin",
    )


def _token_response(response: Response, user: User) -> TokenOut:
    ttl = dt.timedelta(minutes=settings.access_token_minutes)
    return TokenOut(
        access_token=create_token(user, "access", ttl),
        expires_in=int(ttl.total_seconds()),
        user=UserOut.model_validate(user, from_attributes=True),
    )


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenOut:
    per_account, per_client = get_login_limiters()
    client = _client_key(request)
    account_key = f"{client}|{body.email}"
    wait = max(per_account.retry_after(account_key), per_client.retry_after(client))
    if wait:
        raise HTTPException(
            status_code=429, detail="Too many failed sign-in attempts. Try again later.", headers={"Retry-After": str(wait)}
        )

    user = await session.scalar(select(User).where(User.email == body.email))
    # Always run one hash verification so timing does not reveal whether the email exists.
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not ok or not user.is_active:
        per_account.record(account_key)
        per_client.record(client)
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    per_account.reset(account_key)
    _set_refresh_cookie(response, user)
    return _token_response(response, user)


@router.post("/refresh", response_model=TokenOut)
async def refresh(
    request: Request, response: Response, session: Annotated[AsyncSession, Depends(get_session)]
) -> TokenOut:
    """Trades the HttpOnly refresh cookie for a new short-lived access token (and extends the cookie)."""
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not signed in")
    user = await user_from_token(session, token, "refresh")
    _set_refresh_cookie(response, user)
    return _token_response(response, user)


@router.post("/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE, path="/api/admin")


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, session: Annotated[AsyncSession, Depends(get_session)]) -> MeOut:
    stmt = select(Masjid.id, Masjid.name, Masjid.city).order_by(Masjid.name)
    if user.role != "superadmin":
        stmt = stmt.join(MasjidOrganiser, MasjidOrganiser.masjid_id == Masjid.id).where(
            MasjidOrganiser.user_id == user.id
        )
    else:
        stmt = stmt.limit(0)  # a superadmin manages everything; the list endpoint is used instead
    masjids = [MasjidRef(id=r.id, name=r.name, city=r.city) for r in await session.execute(stmt)]
    return MeOut(**UserOut.model_validate(user, from_attributes=True).model_dump(), masjids=masjids)


@router.get("/masjids", response_model=AdminMasjidList)
async def list_masjids(
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminMasjidList:
    """Organisers see only their own masjids; superadmins see all (with search)."""
    term = (q or "").strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = (
        await session.execute(
            LIST_SQL,
            {
                "all": user.role == "superadmin",
                "uid": user.id,
                "pattern": f"%{term}%" if term else None,
                "limit": limit,
                "offset": offset,
            },
        )
    ).mappings().all()
    summary = await summarise_timings(session, [r["id"] for r in rows])
    items = [AdminMasjid(**{k: v for k, v in r.items() if k != "total"}, has_timings=summary[r["id"]][0]) for r in rows]
    return AdminMasjidList(total=rows[0]["total"] if rows else 0, items=items)


@router.get("/masjids/{masjid_id}", response_model=AdminMasjid)
async def get_masjid(masjid: ManagedMasjid, session: Annotated[AsyncSession, Depends(get_session)]) -> AdminMasjid:
    return await load_admin_masjid(session, masjid.id)


@router.get("/masjids/{masjid_id}/timings", response_model=TimingsResponse)
async def get_timings(masjid: ManagedMasjid, session: Annotated[AsyncSession, Depends(get_session)]) -> TimingsResponse:
    return await build_timings(session, masjid.id)


@router.put("/masjids/{masjid_id}/timings", response_model=TimingsResponse)
async def put_timings(
    body: DailyTimingsIn,
    masjid: ManagedMasjid,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TimingsResponse:
    now = dt.datetime.now(dt.timezone.utc)
    existing = {
        r.prayer: r
        for r in await session.scalars(select(AzaanJamaatTiming).where(AzaanJamaatTiming.masjid_id == masjid.id))
    }
    for item in body.timings:
        row = existing.get(item.prayer)
        if item.azaan_time is None and item.jamaat_time is None:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(
                AzaanJamaatTiming(
                    masjid_id=masjid.id,
                    prayer=item.prayer,
                    azaan_time=item.azaan_time,
                    jamaat_time=item.jamaat_time,
                    updated_by=user.id,
                    updated_at=now,
                )
            )
        else:
            row.azaan_time, row.jamaat_time = item.azaan_time, item.jamaat_time
            row.updated_by, row.updated_at = user.id, now  # saving again confirms the times are current
    await session.commit()
    return await build_timings(session, masjid.id)


@router.put("/masjids/{masjid_id}/jumuah", response_model=TimingsResponse)
async def put_jumuah(
    body: JumuahIn,
    masjid: ManagedMasjid,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TimingsResponse:
    now = dt.datetime.now(dt.timezone.utc)
    await session.execute(delete(JumuahTiming).where(JumuahTiming.masjid_id == masjid.id))
    session.add_all(
        JumuahTiming(
            masjid_id=masjid.id,
            shift=number,
            khutbah_time=shift.khutbah_time,
            jamaat_time=shift.jamaat_time,
            notes=(shift.notes or "").strip() or None,
            updated_by=user.id,
            updated_at=now,
        )
        for number, shift in enumerate(body.shifts, start=1)
    )
    await session.commit()
    return await build_timings(session, masjid.id)


@router.put("/masjids/{masjid_id}/eid", response_model=TimingsResponse)
async def put_eid(
    body: EidIn,
    masjid: ManagedMasjid,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TimingsResponse:
    years = (current_year(), current_year() + 1)
    bad = sorted({e.year for e in body.entries} - set(years))
    if bad:
        raise HTTPException(status_code=422, detail=f"Eid timings can be entered for {years[0]} and {years[1]} only")
    now = dt.datetime.now(dt.timezone.utc)
    await session.execute(delete(EidTiming).where(EidTiming.masjid_id == masjid.id, EidTiming.year.in_(years)))
    session.add_all(
        EidTiming(
            masjid_id=masjid.id,
            eid_type=e.eid_type,
            year=e.year,
            takbeer_time=e.takbeer_time,
            jamaat_time=e.jamaat_time,
            location_note=(e.location_note or "").strip() or None,
            notes=(e.notes or "").strip() or None,
            updated_by=user.id,
            updated_at=now,
        )
        for e in body.entries
    )
    await session.commit()
    return await build_timings(session, masjid.id)


@router.post("/masjids/{masjid_id}/photo", response_model=AdminMasjid)
async def upload_photo(
    masjid: ManagedMasjid,
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File()],
) -> AdminMasjid:
    data = await file.read(settings.max_photo_bytes + 1)
    if len(data) > settings.max_photo_bytes:
        raise HTTPException(status_code=413, detail=f"Photo is larger than {settings.max_photo_bytes // (1024 * 1024)} MB")
    try:
        url = await run_in_threadpool(store_photo, settings, masjid.id, data)
    except InvalidPhoto as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    old = masjid.photo_url
    masjid.photo_url = url
    await session.commit()
    remove_photo(settings, old)
    return await load_admin_masjid(session, masjid.id)


@router.delete("/masjids/{masjid_id}/photo", response_model=AdminMasjid)
async def delete_photo(masjid: ManagedMasjid, session: Annotated[AsyncSession, Depends(get_session)]) -> AdminMasjid:
    old = masjid.photo_url
    masjid.photo_url = None
    await session.commit()
    remove_photo(settings, old)
    return await load_admin_masjid(session, masjid.id)
