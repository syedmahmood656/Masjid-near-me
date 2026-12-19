"""Masjid ingestion from OpenStreetMap via the Overpass API (cached through `fetched_areas`)."""
import asyncio
import datetime as dt
import json
import logging
from dataclasses import dataclass, field

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.services.throttle import OutboundLimiter

log = logging.getLogger(__name__)

QUERY = """[out:json][timeout:25];
nwr["amenity"="place_of_worship"]["religion"="muslim"](around:{radius},{lat},{lng});
out center tags;"""


@dataclass
class OsmMasjid:
    osm_id: str
    name: str
    lat: float
    lng: float
    address: str | None = None
    city: str | None = None
    phone: str | None = None
    facilities: dict = field(default_factory=dict)


def parse_elements(payload: dict) -> list[OsmMasjid]:
    """Turn an Overpass JSON response into masjid records (ways/relations use their centre)."""
    found: dict[str, OsmMasjid] = {}
    for el in payload.get("elements", []):
        kind, ident = el.get("type"), el.get("id")
        point = el if kind == "node" else el.get("center")
        if kind not in {"node", "way", "relation"} or ident is None or not point:
            continue
        if "lat" not in point or "lon" not in point:
            continue
        tags = el.get("tags", {})
        street = " ".join(p for p in (tags.get("addr:housenumber"), tags.get("addr:street")) if p)
        address = ", ".join(p for p in (street, tags.get("addr:suburb"), tags.get("addr:postcode")) if p)
        facilities = {"wheelchair": True} if tags.get("wheelchair") == "yes" else {}
        osm_id = f"{kind}/{ident}"
        found[osm_id] = OsmMasjid(
            osm_id=osm_id,
            name=(tags.get("name:en") or tags.get("name") or "Masjid").strip(),
            lat=float(point["lat"]),
            lng=float(point["lon"]),
            address=address or None,
            city=tags.get("addr:city"),
            phone=tags.get("phone") or tags.get("contact:phone"),
            facilities=facilities,
        )
    return list(found.values())


# Existing values win over OSM data so manual edits survive refreshes; only the position follows OSM.
UPSERT = text(
    """
    INSERT INTO masjids (osm_id, name, location, address, city, phone, facilities, source)
    VALUES (:osm_id, :name,
            ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision), CAST(:lat AS double precision)), 4326)::geography,
            :address, :city, :phone, CAST(:facilities AS jsonb), 'osm')
    ON CONFLICT (osm_id) DO UPDATE SET
        location = EXCLUDED.location,
        address = COALESCE(masjids.address, EXCLUDED.address),
        city = COALESCE(masjids.city, EXCLUDED.city),
        phone = COALESCE(masjids.phone, EXCLUDED.phone),
        facilities = EXCLUDED.facilities || masjids.facilities
    """
)

COVERED = text(
    """
    SELECT 1 FROM fetched_areas
    WHERE source = 'osm' AND fetched_at > :cutoff
      AND ST_Distance(center, ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision),
                                                      CAST(:lat AS double precision)), 4326)::geography)
          + :req_radius <= radius_m
    LIMIT 1
    """
)

RECORD_AREA = text(
    """
    INSERT INTO fetched_areas (center, radius_m, source)
    VALUES (ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision), CAST(:lat AS double precision)), 4326)::geography,
            :radius_m, 'osm')
    """
)


class OverpassService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client or httpx.AsyncClient(
            timeout=settings.overpass_timeout, headers={"User-Agent": settings.user_agent}
        )
        self._limiter = OutboundLimiter(settings.overpass_min_interval)
        self._lock = asyncio.Lock()  # one ingestion at a time; also stops duplicate fetches

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _fetch(self, lat: float, lng: float, radius_m: int) -> list[OsmMasjid]:
        await self._limiter.wait()
        response = await self._client.post(
            self.settings.overpass_url, data={"data": QUERY.format(radius=radius_m, lat=lat, lng=lng)}
        )
        response.raise_for_status()
        return parse_elements(response.json())

    async def upsert(self, session: AsyncSession, masjids: list[OsmMasjid]) -> None:
        if not masjids:
            return
        await session.execute(
            UPSERT,
            [
                {
                    "osm_id": m.osm_id,
                    "name": m.name,
                    "lat": m.lat,
                    "lng": m.lng,
                    "address": m.address,
                    "city": m.city,
                    "phone": m.phone,
                    "facilities": json.dumps(m.facilities),
                }
                for m in masjids
            ],
        )

    async def ensure_area_loaded(self, session: AsyncSession, lat: float, lng: float, radius_m: int) -> bool:
        """Make sure masjids around the point are in the DB. Returns True when data is fresh.

        On upstream failure the caller still serves whatever is already stored.
        """
        cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=self.settings.overpass_refresh_days)
        params = {"lat": lat, "lng": lng, "req_radius": radius_m, "cutoff": cutoff}
        async with self._lock:
            if (await session.execute(COVERED, params)).first():
                return True
            fetch_radius = min(
                max(radius_m, self.settings.overpass_min_fetch_radius_m),
                self.settings.overpass_max_fetch_radius_m,
            )
            try:
                masjids = await self._fetch(lat, lng, fetch_radius)
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("Overpass fetch failed: %s", type(exc).__name__)
                return False
            await self.upsert(session, masjids)
            await session.execute(RECORD_AREA, {"lat": lat, "lng": lng, "radius_m": fetch_radius})
            await session.commit()
            return True
