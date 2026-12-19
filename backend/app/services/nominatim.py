"""Geocoding through Nominatim: cached, and limited to 1 request/second per the usage policy."""
import httpx

from app.config import Settings
from app.schemas import GeocodePlace
from app.services.throttle import OutboundLimiter, TTLCache


class GeocodeUpstreamError(Exception):
    pass


class NominatimService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client or httpx.AsyncClient(
            timeout=settings.nominatim_timeout, headers={"User-Agent": settings.user_agent}
        )
        self._limiter = OutboundLimiter(settings.nominatim_min_interval, settings.nominatim_max_waiters)
        self._cache: TTLCache[list[GeocodePlace]] = TTLCache(
            settings.geocode_cache_ttl, settings.geocode_cache_size
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, query: str) -> list[GeocodePlace]:
        key = " ".join(query.lower().split())
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        await self._limiter.wait()  # may raise TooManyWaiters
        params = {"q": query, "format": "jsonv2", "limit": "5"}
        if self.settings.nominatim_country_codes:
            params["countrycodes"] = self.settings.nominatim_country_codes
        try:
            response = await self._client.get(f"{self.settings.nominatim_url}/search", params=params)
            response.raise_for_status()
            rows = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GeocodeUpstreamError from exc

        places = [
            GeocodePlace(name=row["display_name"], lat=float(row["lat"]), lng=float(row["lon"]))
            for row in rows
            if "lat" in row and "lon" in row and "display_name" in row
        ][:5]
        self._cache.set(key, places)
        return places
