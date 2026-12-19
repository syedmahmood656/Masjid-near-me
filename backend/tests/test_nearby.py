import datetime as dt
import math

import httpx
import pytest
import respx
from sqlalchemy import text

from app.config import get_settings
from app.services.overpass import OverpassService, parse_elements
from app.services.timings import next_jamaat
from tests.conftest import HYD, node, way

OVERPASS = get_settings().overpass_url
LAT, LNG = HYD


def haversine(lat1, lng1, lat2, lng2) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# Deliberately unordered; the last one is ~11 km away.
ELEMENTS = [
    node(3, LAT + 0.020, LNG, "Far Masjid"),
    way(2, LAT + 0.010, LNG, "Mid Masjid"),
    node(1, LAT + 0.002, LNG, "Near Masjid"),
    node(4, LAT + 0.100, LNG, "Very Far Masjid"),
]


@respx.mock
async def test_nearby_sorted_by_distance_and_filtered_by_radius(client):
    route = respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))

    res = await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG, "radius_km": 3})
    assert res.status_code == 200
    body = res.json()

    assert [m["name"] for m in body["masjids"]] == ["Near Masjid", "Mid Masjid", "Far Masjid"]
    distances = [m["distance_m"] for m in body["masjids"]]
    assert distances == sorted(distances)
    assert distances[0] == pytest.approx(haversine(LAT, LNG, LAT + 0.002, LNG), abs=10)
    assert all(d <= 3000 for d in distances)
    assert body["masjids"][0]["has_timings"] is False
    assert body["masjids"][0]["next_jamaat"] is None
    assert route.call_count == 1


@respx.mock
async def test_second_search_in_covered_area_does_not_call_overpass(client):
    route = respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))
    params = {"lat": LAT, "lng": LNG, "radius_km": 3}

    await client.get("/api/masjids/nearby", params=params)
    await client.get("/api/masjids/nearby", params={**params, "lat": LAT + 0.01})  # still inside 5 km fetch
    assert route.call_count == 1


@respx.mock
async def test_stale_area_is_refetched(client, session):
    route = respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))
    params = {"lat": LAT, "lng": LNG, "radius_km": 3}

    await client.get("/api/masjids/nearby", params=params)
    await session.execute(text("UPDATE fetched_areas SET fetched_at = now() - interval '31 days'"))
    await session.commit()
    await client.get("/api/masjids/nearby", params=params)
    assert route.call_count == 2


@respx.mock
async def test_upstream_failure_serves_stored_data_and_does_not_cache_failure(client):
    route = respx.post(OVERPASS).mock(
        side_effect=[httpx.Response(504), httpx.Response(200, json={"elements": ELEMENTS})]
    )
    params = {"lat": LAT, "lng": LNG}

    res = await client.get("/api/masjids/nearby", params=params)
    assert res.status_code == 200
    assert res.json()["masjids"] == []

    res = await client.get("/api/masjids/nearby", params=params)
    assert route.call_count == 2  # the failed fetch was not recorded as a fetched area
    assert res.json()["count"] == 3


async def test_upsert_is_idempotent_and_preserves_manual_edits(session):
    service = OverpassService(get_settings())
    masjids = parse_elements({"elements": ELEMENTS})

    await service.upsert(session, masjids)
    await service.upsert(session, masjids)
    await session.commit()
    count = (await session.execute(text("SELECT count(*) FROM masjids"))).scalar_one()
    assert count == 4

    await session.execute(text("UPDATE masjids SET phone = '+91 99999 00000', name = 'Edited' WHERE osm_id = 'node/1'"))
    await session.commit()
    await service.upsert(session, parse_elements({"elements": [node(1, LAT + 0.002, LNG, "Near Masjid", phone="000")]}))
    await session.commit()
    row = (await session.execute(text("SELECT name, phone FROM masjids WHERE osm_id = 'node/1'"))).one()
    assert tuple(row) == ("Edited", "+91 99999 00000")
    await service.aclose()


def test_parse_elements_handles_ways_tags_and_junk():
    parsed = parse_elements(
        {
            "elements": [
                node(1, 1.0, 2.0, "A", **{"addr:street": "Main Rd", "addr:housenumber": "5", "addr:city": "Karimnagar", "wheelchair": "yes"}),
                way(9, 3.0, 4.0, "B"),
                {"type": "way", "id": 10},  # no centre -> skipped
                {"type": "node", "id": 11, "lat": 1.0, "lon": 2.0},  # unnamed -> fallback name
            ]
        }
    )
    by_id = {m.osm_id: m for m in parsed}
    assert by_id["node/1"].address == "5 Main Rd" and by_id["node/1"].city == "Karimnagar"
    assert by_id["node/1"].facilities == {"wheelchair": True}
    assert by_id["way/9"].lat == 3.0 and by_id["way/9"].lng == 4.0
    assert "way/10" not in by_id
    assert by_id["node/11"].name == "Masjid"


@respx.mock
async def test_detail_has_directions_and_404(client):
    respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))
    res = await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG})
    masjid_id = res.json()["masjids"][0]["id"]

    detail = (await client.get(f"/api/masjids/{masjid_id}")).json()
    assert detail["name"] == "Near Masjid"
    assert f"{LAT + 0.002:.6f}" in detail["directions"]["google"]
    assert detail["directions"]["apple"].startswith("https://maps.apple.com/")
    assert detail["directions"]["osm"].startswith("https://www.openstreetmap.org/directions")
    assert "google_place_id" not in detail

    assert (await client.get("/api/masjids/999999")).status_code == 404


@respx.mock
async def test_search_by_name_and_city_and_wildcard_escaping(client):
    respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))
    await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG})

    assert [r["name"] for r in (await client.get("/api/search", params={"q": "near"})).json()] == ["Near Masjid"]
    assert (await client.get("/api/search", params={"q": "%%"})).json() == []
    assert (await client.get("/api/search", params={"q": "a"})).status_code == 422


@pytest.mark.parametrize("params", [{"lat": 91, "lng": 0}, {"lat": 0, "lng": 181}, {"lat": 0, "lng": 0, "radius_km": 26}, {"lat": 0, "lng": 0, "radius_km": 0}])
async def test_nearby_validates_input(client, params):
    assert (await client.get("/api/masjids/nearby", params=params)).status_code == 422


def test_next_jamaat_picks_earliest_upcoming():
    rows = [
        ("fajr", dt.time(5, 0), dt.time(5, 15)),
        ("dhuhr", dt.time(13, 0), dt.time(13, 30)),
        ("asr", None, dt.time(16, 30)),
        ("isha", dt.time(20, 0), None),
    ]
    assert next_jamaat(rows, dt.time(14, 0)).model_dump() == {"prayer": "asr", "time": "16:30"}
    assert next_jamaat(rows, dt.time(17, 0)) is None
    assert next_jamaat([], dt.time(1, 0)) is None


@respx.mock
async def test_has_timings_and_next_jamaat_in_nearby(client, session):
    respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": ELEMENTS}))
    await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG})
    await session.execute(
        text(
            "INSERT INTO azaan_jamaat_timings (masjid_id, prayer, azaan_time, jamaat_time) "
            "SELECT id, 'isha', '23:58', '23:59' FROM masjids WHERE osm_id = 'node/1'"
        )
    )
    await session.commit()

    first = (await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG})).json()["masjids"][0]
    assert first["has_timings"] is True
    # 23:59 jamaat is "upcoming" at any time of day except the final minute.
    assert first["next_jamaat"] in (None, {"prayer": "isha", "time": "23:59"})
