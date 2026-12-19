from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import get_google_places, get_overpass, get_session
from app.schemas import MasjidDetail, MasjidNearby, NearbyResponse, PhotoCredit, SearchResult
from app.services.geo import directions_urls
from app.services.google_places import GooglePlacesService, GoogleUnavailable, proxy_photo_path
from app.services.overpass import OverpassService
from app.services.timings import summarise_timings

router = APIRouter(prefix="/api", tags=["masjids"])
settings = get_settings()

NEARBY_SQL = text(
    """
    SELECT m.id, m.name, m.address, m.city, m.photo_url, m.facilities,
           CASE WHEN m.photo_url = '/api/masjids/' || m.id || '/photo' THEN m.google_photo_credit END AS photo_credit,
           ST_Y(m.location::geometry) AS lat, ST_X(m.location::geometry) AS lng,
           ST_Distance(m.location, p.pt) AS distance_m
    FROM masjids m,
         (SELECT ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision),
                                         CAST(:lat AS double precision)), 4326)::geography AS pt) p
    WHERE ST_DWithin(m.location, p.pt, :radius_m)
    ORDER BY distance_m, m.id
    LIMIT :limit
    """
)

DETAIL_SQL = text(
    """
    SELECT id, name, address, city, phone, facilities, source, photo_url, created_at, updated_at,
           CASE WHEN photo_url = '/api/masjids/' || id || '/photo' THEN google_photo_credit END AS photo_credit,
           (google_place_id IS NOT NULL) AS google_attribution,
           ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lng
    FROM masjids WHERE id = :id
    """
)

SEARCH_SQL = text(
    """
    SELECT id, name, address, city,
           ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lng
    FROM masjids
    WHERE name ILIKE :pattern OR city ILIKE :pattern
    ORDER BY (name ILIKE :prefix) DESC, name
    LIMIT 20
    """
)


def _is_proxy(photo_url: str | None, masjid_id: int) -> bool:
    return photo_url == proxy_photo_path(masjid_id)


def _public_photo(photo_url: str | None, masjid_id: int, google_on: bool) -> str | None:
    """A Google photo is only offered while the feature is on; uploaded photos always are."""
    return None if _is_proxy(photo_url, masjid_id) and not google_on else photo_url


def _credit(credit: dict | None, photo_url: str | None, masjid_id: int, google_on: bool) -> PhotoCredit | None:
    return PhotoCredit(**credit) if credit and google_on and _is_proxy(photo_url, masjid_id) else None


@router.get("/masjids/nearby", response_model=NearbyResponse)
async def nearby(
    session: Annotated[AsyncSession, Depends(get_session)],
    overpass: Annotated[OverpassService, Depends(get_overpass)],
    google: Annotated[GooglePlacesService, Depends(get_google_places)],
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
    radius_km: Annotated[float, Query(gt=0, le=settings.max_radius_km)] = settings.default_radius_km,
) -> NearbyResponse:
    radius_m = int(radius_km * 1000)
    await overpass.ensure_area_loaded(session, lat, lng, radius_m)
    await google.ensure_area_loaded(session, lat, lng)  # no-op unless GOOGLE_PLACES_API_KEY is set

    rows = (
        await session.execute(
            NEARBY_SQL, {"lat": lat, "lng": lng, "radius_m": radius_m, "limit": settings.max_results}
        )
    ).mappings().all()
    summary = await summarise_timings(session, [r["id"] for r in rows])

    google_on = google.enabled
    masjids = [
        MasjidNearby(
            id=r["id"],
            name=r["name"],
            address=r["address"],
            city=r["city"],
            distance_m=round(r["distance_m"]),
            lat=r["lat"],
            lng=r["lng"],
            photo_url=_public_photo(r["photo_url"], r["id"], google_on),
            photo_credit=_credit(r["photo_credit"], r["photo_url"], r["id"], google_on),
            facilities=r["facilities"],
            has_timings=summary[r["id"]][0],
            next_jamaat=summary[r["id"]][1],
        )
        for r in rows
    ]
    return NearbyResponse(count=len(masjids), radius_km=radius_km, masjids=masjids)


@router.get("/masjids/{masjid_id}", response_model=MasjidDetail)
async def masjid_detail(
    masjid_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    google: Annotated[GooglePlacesService, Depends(get_google_places)],
) -> MasjidDetail:
    row = (await session.execute(DETAIL_SQL, {"id": masjid_id})).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    data = dict(row)
    data["photo_credit"] = _credit(row["photo_credit"], row["photo_url"], masjid_id, google.enabled)
    data["photo_url"] = _public_photo(row["photo_url"], masjid_id, google.enabled)
    data["google_attribution"] = bool(row["google_attribution"]) and google.enabled
    return MasjidDetail(**data, directions=directions_urls(row["lat"], row["lng"]))


@router.get("/masjids/{masjid_id}/photo", include_in_schema=False)
async def masjid_google_photo(
    masjid_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    google: Annotated[GooglePlacesService, Depends(get_google_places)],
) -> Response:
    """The masjid's Google photo, fetched and cached server-side so the API key never reaches the browser."""
    ref = await session.scalar(text("SELECT google_photo_ref FROM masjids WHERE id = :id"), {"id": masjid_id})
    if not google.enabled or not ref:
        raise HTTPException(status_code=404, detail="No photo")
    try:
        image = await google.get_photo(masjid_id, ref)
    except GoogleUnavailable:
        raise HTTPException(status_code=502, detail="Photo temporarily unavailable") from None
    return Response(content=image, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/search", response_model=list[SearchResult])
async def search(
    session: Annotated[AsyncSession, Depends(get_session)],
    q: Annotated[str, Query(min_length=2, max_length=100)],
) -> list[SearchResult]:
    term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = (
        await session.execute(SEARCH_SQL, {"pattern": f"%{term}%", "prefix": f"{term}%"})
    ).mappings().all()
    return [SearchResult(**r) for r in rows]
