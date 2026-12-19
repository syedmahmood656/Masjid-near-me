import asyncio
import time

import httpx
import pytest
import respx

from app.config import Settings
from app.services.nominatim import NominatimService
from app.services.throttle import TooManyWaiters

NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
ROWS = [{"display_name": "Charminar, Hyderabad, Telangana, India", "lat": "17.3616", "lon": "78.4747"}]


def make_service(**overrides) -> NominatimService:
    return NominatimService(Settings(**overrides))


@respx.mock
async def test_geocode_endpoint_returns_places(client):
    route = respx.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(200, json=ROWS))
    res = await client.get("/api/geocode", params={"q": "Charminar"})
    assert res.status_code == 200
    assert res.json() == [{"name": ROWS[0]["display_name"], "lat": 17.3616, "lng": 78.4747}]
    sent = route.calls.last.request
    assert "NamazFinder" in sent.headers["user-agent"]


@respx.mock
async def test_geocode_results_are_cached(client):
    route = respx.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(200, json=ROWS))
    await client.get("/api/geocode", params={"q": "Charminar"})
    await client.get("/api/geocode", params={"q": "  charminar "})
    assert route.call_count == 1


@respx.mock
async def test_outgoing_calls_are_spaced_by_min_interval():
    respx.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(200, json=ROWS))
    service = make_service(nominatim_min_interval=0.3)
    start = time.monotonic()
    await asyncio.gather(*(service.search(f"place {i}") for i in range(3)))
    assert time.monotonic() - start >= 0.6 - 0.05  # 3 calls -> 2 enforced gaps
    await service.aclose()


def test_default_policy_is_one_request_per_second():
    # The test environment overrides the interval to 0, so check the shipped default.
    assert Settings.model_fields["nominatim_min_interval"].default == 1.0


@respx.mock
async def test_queue_is_capped():
    respx.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(200, json=ROWS))
    service = make_service(nominatim_min_interval=0.5, nominatim_max_waiters=2)
    results = await asyncio.gather(*(service.search(f"p{i}") for i in range(4)), return_exceptions=True)
    # One call sleeps for its slot, one queues behind it; the fourth is rejected.
    assert sum(isinstance(r, TooManyWaiters) for r in results) == 1
    assert sum(isinstance(r, list) for r in results) == 3
    await service.aclose()


@respx.mock
async def test_upstream_error_becomes_502(client):
    respx.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(503))
    assert (await client.get("/api/geocode", params={"q": "nowhere"})).status_code == 502


@pytest.mark.parametrize("q", ["a", "x" * 201])
async def test_geocode_validates_query(client, q):
    assert (await client.get("/api/geocode", params={"q": q})).status_code == 422


async def test_health(client):
    res = await client.get("/api/health")
    assert res.status_code == 200 and res.json() == {"status": "ok"}
