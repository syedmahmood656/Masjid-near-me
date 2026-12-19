"""Optional Google Places enrichment (feature flag: GOOGLE_PLACES_API_KEY; empty = fully disabled).

Google results are merged into the masjids already imported from OpenStreetMap. A Google place that matches an
existing masjid (within ~50 m and a similar name) is linked to it and only fills gaps; the rest are added with
source = 'google'. Photos are never fetched by the browser: the API key stays here and /api/masjids/{id}/photo
proxies and caches them.
"""
import asyncio
import datetime as dt
import hashlib
import json
import logging
import math
import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.services.photos import InvalidPhoto, normalise_image
from app.services.throttle import DailyBudget, OutboundLimiter

log = logging.getLogger(__name__)

# One fixed, minimal field mask keeps every search in the cheapest tier that still returns what we use.
FIELD_MASK = ",".join(
    (
        "places.id",
        "places.displayName",
        "places.location",
        "places.formattedAddress",
        "places.nationalPhoneNumber",
        "places.photos.name",
        "places.photos.authorAttributions",
    )
)
MAX_RESULTS = 20  # the most one Nearby Search call returns
PHOTO_REF = re.compile(r"^places/[A-Za-z0-9_-]+/photos/[A-Za-z0-9_-]+$")
MAX_PHOTO_BYTES = 8 * 1024 * 1024

# Words that carry no identity in a masjid's name.
_GENERIC = {"masjid", "masjed", "masjeed", "mosque", "mashid", "jama", "jame", "jamia", "jamiah", "e", "ul", "al", "el", "the", "of"}


def proxy_photo_path(masjid_id: int) -> str:
    return f"/api/masjids/{masjid_id}/photo"


@dataclass
class GooglePlace:
    place_id: str
    name: str
    lat: float
    lng: float
    address: str | None = None
    phone: str | None = None
    photo_ref: str | None = None
    photo_credit: dict | None = None


def parse_places(payload: dict) -> list[GooglePlace]:
    found: list[GooglePlace] = []
    for item in payload.get("places", []):
        place_id = item.get("id")
        point = item.get("location") or {}
        if not place_id or "latitude" not in point or "longitude" not in point:
            continue
        photo_ref = credit = None
        photos = item.get("photos") or []
        if photos and PHOTO_REF.match(photos[0].get("name", "")):
            photo_ref = photos[0]["name"]
            author = (photos[0].get("authorAttributions") or [{}])[0]
            uri = author.get("uri") or ""
            credit = {"name": (author.get("displayName") or "")[:120] or None, "uri": uri if uri.startswith("https://") else None}
        found.append(
            GooglePlace(
                place_id=place_id,
                name=((item.get("displayName") or {}).get("text") or "Masjid").strip(),
                lat=float(point["latitude"]),
                lng=float(point["longitude"]),
                address=(item.get("formattedAddress") or "").strip() or None,
                phone=(item.get("nationalPhoneNumber") or "").strip() or None,
                photo_ref=photo_ref,
                photo_credit=credit,
            )
        )
    return found


def cell_center(lat: float, lng: float, step: float) -> tuple[float, float]:
    """Centre of the grid cell containing the point. Searching from cell centres means repeated or slightly
    different positions share one cached (paid) search, and the user's exact position never leaves our server."""
    return (
        round((math.floor(lat / step) + 0.5) * step, 6),
        round((math.floor(lng / step) + 0.5) * step, 6),
    )


# ---------- name matching ----------
def _tokens(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    words = re.sub(r"[\W_]+", " ", plain).split()
    return [w for w in words if w not in _GENERIC]


def _has_latin(tokens: list[str]) -> bool:
    return any(re.search(r"[a-z]", t) for t in tokens)


def names_match(a: str, b: str, distance_m: float, threshold: float = 0.55) -> bool:
    """True when two names plausibly describe the same masjid, given that they are `distance_m` apart.

    Anything within ~15 m is the same building, whatever the spelling (Mecca / Makkah). Generic names ("Masjid")
    match anything nearby; a name in another script (Urdu or Telugu against English) cannot be compared by
    spelling, so it matches only when the two points are almost the same spot.
    """
    ta, tb = _tokens(a), _tokens(b)
    if distance_m <= 15 or not ta or not tb:
        return True
    if _has_latin(ta) != _has_latin(tb):
        return distance_m <= 25
    ja, jb = " ".join(ta), " ".join(tb)
    if SequenceMatcher(None, ja, jb).ratio() >= threshold:
        return True
    return bool(set(ta) & set(tb))


# ---------- SQL ----------
POINT = "ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision), CAST(:lat AS double precision)), 4326)::geography"

COVERED = text(
    f"""
    SELECT 1 FROM fetched_areas
    WHERE source = 'google' AND fetched_at > :cutoff AND ST_DWithin(center, {POINT}, 5)
    LIMIT 1
    """
)
RECORD_AREA = text(f"INSERT INTO fetched_areas (center, radius_m, source) VALUES ({POINT}, :radius_m, 'google')")
BY_PLACE_ID = text("SELECT id FROM masjids WHERE google_place_id = :pid")
CANDIDATES = text(
    f"""
    SELECT m.id, m.name, m.google_place_id, ST_Distance(m.location, p.pt) AS distance_m
    FROM masjids m, (SELECT {POINT} AS pt) p
    WHERE ST_DWithin(m.location, p.pt, :within)
    ORDER BY distance_m, m.id
    """
)
INSERT = text(
    f"""
    INSERT INTO masjids (name, location, source, google_place_id)
    VALUES (:name, {POINT}, 'google', :pid) RETURNING id
    """
)
# Existing values always win; Google only fills gaps and keeps its own photo reference current.
LINK = text(
    f"""
    UPDATE masjids SET
        google_place_id = :pid,
        address = COALESCE(address, CASE WHEN :fill THEN CAST(:address AS text) END),
        phone = COALESCE(phone, CASE WHEN :fill THEN CAST(:phone AS varchar) END),
        location = CASE WHEN source = 'google' THEN {POINT} ELSE location END,
        google_photo_ref = CAST(:photo_ref AS text),
        google_photo_credit = CAST(:credit AS jsonb),
        photo_url = CASE
            WHEN CAST(:photo_ref AS text) IS NULL AND photo_url = '/api/masjids/' || id || '/photo' THEN NULL
            ELSE COALESCE(photo_url, CASE WHEN CAST(:photo_ref AS text) IS NOT NULL THEN '/api/masjids/' || id || '/photo' END)
        END
    WHERE id = :id
    """
)


class GoogleUnavailable(Exception):
    """Google could not supply the requested data right now."""


class GooglePlacesService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client
        self._limiter = OutboundLimiter(settings.google_places_min_interval)
        self._searches = DailyBudget(settings.google_places_max_searches_per_day)
        self._photos = DailyBudget(settings.google_places_max_photos_per_day)
        self._lock = asyncio.Lock()  # one ingestion at a time; also stops duplicate paid fetches
        self._photo_slots = asyncio.Semaphore(4)

    @property
    def enabled(self) -> bool:
        return self.settings.google_places_enabled

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:  # created only when the feature is actually used
            self._client = httpx.AsyncClient(
                timeout=self.settings.google_places_timeout,
                headers={"User-Agent": self.settings.user_agent, "X-Goog-Api-Key": self.settings.google_places_api_key.strip()},
                follow_redirects=True,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    # ---------- nearby enrichment ----------
    async def _search(self, lat: float, lng: float, radius_m: int) -> list[GooglePlace]:
        await self._limiter.wait()
        response = await self._http().post(
            f"{self.settings.google_places_url}/places:searchNearby",
            headers={"X-Goog-FieldMask": FIELD_MASK},
            json={
                "includedTypes": ["mosque"],
                "maxResultCount": MAX_RESULTS,
                "rankPreference": "DISTANCE",
                "languageCode": "en",
                "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(radius_m)}},
            },
        )
        response.raise_for_status()
        return parse_places(response.json())

    async def ensure_area_loaded(self, session: AsyncSession, lat: float, lng: float) -> bool:
        """Merge Google's masjids for the point's grid cell into the DB (at most the 20 nearest the cell centre,
        which is all one Nearby Search returns). Never raises: any failure leaves the OSM data as it is."""
        if not self.enabled:
            return False
        s = self.settings
        lat, lng = cell_center(lat, lng, s.google_places_cell_degrees)
        cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=s.google_places_refresh_days)
        async with self._lock:
            if (await session.execute(COVERED, {"lat": lat, "lng": lng, "cutoff": cutoff})).first():
                return True
            if not self._searches.try_spend():
                log.warning("Google Places daily search limit reached; serving existing data only.")
                return False
            fetch_radius = s.google_places_fetch_radius_m
            try:
                places = await self._search(lat, lng, fetch_radius)
            except httpx.HTTPStatusError as exc:
                log.warning("Google Places search failed: HTTP %s %s", exc.response.status_code, _google_status(exc.response))
                return False
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("Google Places search failed: %s", type(exc).__name__)
                return False
            try:
                await self._merge(session, places)
                await session.execute(RECORD_AREA, {"lat": lat, "lng": lng, "radius_m": fetch_radius})
                await session.commit()
            except Exception:
                await session.rollback()
                log.exception("Could not merge Google Places results")
                return False
            return True

    async def _merge(self, session: AsyncSession, places: list[GooglePlace]) -> None:
        for place in places:
            masjid_id = (await session.execute(BY_PLACE_ID, {"pid": place.place_id})).scalar()
            if masjid_id is None:
                nearby = (
                    await session.execute(
                        CANDIDATES, {"lat": place.lat, "lng": place.lng, "within": self.settings.google_places_match_distance_m}
                    )
                ).mappings().all()
                twin = next((c for c in nearby if names_match(place.name, c["name"], c["distance_m"])), None)
                if twin is not None and twin["google_place_id"] is not None:
                    continue  # another Google listing of a masjid we already have
                if twin is not None:
                    masjid_id = twin["id"]
                else:
                    masjid_id = (await session.execute(INSERT, {"name": place.name[:255], "lat": place.lat, "lng": place.lng, "pid": place.place_id})).scalar_one()
            await session.execute(
                LINK,
                {
                    "id": masjid_id,
                    "pid": place.place_id,
                    "fill": self.settings.google_places_fill_contact,
                    "address": place.address,
                    "phone": (place.phone or "")[:60] or None,
                    "lat": place.lat,
                    "lng": place.lng,
                    "photo_ref": place.photo_ref,
                    "credit": json.dumps(place.photo_credit) if place.photo_credit else None,
                },
            )

    # ---------- photo proxy ----------
    def _cache_file(self, masjid_id: int, photo_ref: str) -> Path:
        digest = hashlib.sha256(photo_ref.encode()).hexdigest()[:16]
        return Path(self.settings.google_photo_cache_dir) / f"{masjid_id}-{digest}.jpg"

    async def get_photo(self, masjid_id: int, photo_ref: str) -> bytes:
        """The masjid's Google photo as JPEG bytes, from the disk cache when it is fresh enough."""
        if not self.enabled or not PHOTO_REF.match(photo_ref):
            raise GoogleUnavailable("Google photos are not available")
        path = self._cache_file(masjid_id, photo_ref)
        ttl = self.settings.google_places_refresh_days * 86400
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            return path.read_bytes()
        async with self._photo_slots:
            if path.exists() and time.time() - path.stat().st_mtime < ttl:  # filled while we waited
                return path.read_bytes()
            if not self._photos.try_spend():
                log.warning("Google Places daily photo limit reached.")
                raise GoogleUnavailable("Photo limit reached")
            width = self.settings.google_photo_width
            try:
                await self._limiter.wait()
                response = await self._http().get(
                    f"{self.settings.google_places_url}/{photo_ref}/media", params={"maxWidthPx": width}
                )
                response.raise_for_status()
                if len(response.content) > MAX_PHOTO_BYTES:
                    raise GoogleUnavailable("Photo too large")
                jpeg = await run_in_threadpool(normalise_image, response.content, width)
            except httpx.HTTPStatusError as exc:
                log.warning("Google photo fetch failed: HTTP %s", exc.response.status_code)
                raise GoogleUnavailable("Photo fetch failed") from None
            except (httpx.HTTPError, InvalidPhoto) as exc:
                log.warning("Google photo fetch failed: %s", type(exc).__name__)
                raise GoogleUnavailable("Photo fetch failed") from None
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_bytes(jpeg)
            tmp.replace(path)
            for old in path.parent.glob(f"{masjid_id}-*.jpg"):  # a changed reference replaces the old copy
                if old != path:
                    old.unlink(missing_ok=True)
            return jpeg


def _google_status(response: httpx.Response) -> str:
    try:
        return str((response.json().get("error") or {}).get("status", ""))
    except ValueError:
        return ""
