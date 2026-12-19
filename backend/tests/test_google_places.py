import io
import json

import httpx
import pytest
import respx
from PIL import Image
from sqlalchemy import text

from app.config import Settings, get_settings
from app.deps import get_google_places
from app.main import app
from app.services.google_places import FIELD_MASK, GooglePlacesService, cell_center, names_match, parse_places
from tests.conftest import HYD, node

LAT, LNG = HYD
OVERPASS = get_settings().overpass_url
SEARCH = "https://places.googleapis.com/v1/places:searchNearby"
KEY = "test-key-SECRET-123"
PHOTO_REF = "places/gp1/photos/REF1"
MEDIA = f"https://places.googleapis.com/v1/{PHOTO_REF}/media"
# 0.0003 degrees of latitude is about 33 m
NEAR = 0.0003


def make_service(tmp_path, **overrides) -> GooglePlacesService:
    settings = Settings(
        google_places_api_key=KEY, google_places_min_interval=0, google_photo_cache_dir=str(tmp_path / "gcache"), **overrides
    )
    return GooglePlacesService(settings)


@pytest.fixture
def google(tmp_path):
    service = make_service(tmp_path)
    app.dependency_overrides[get_google_places] = lambda: service
    yield service
    app.dependency_overrides.pop(get_google_places, None)


def gplace(pid="gp1", name="Masjid-e-Aqsa", lat=LAT, lng=LNG, address="1-2-3 Main Rd, Hyderabad", phone="040 1234 5678", photo=True):
    item = {"id": pid, "displayName": {"text": name}, "location": {"latitude": lat, "longitude": lng}}
    if address:
        item["formattedAddress"] = address
    if phone:
        item["nationalPhoneNumber"] = phone
    if photo:
        item["photos"] = [{"name": f"places/{pid}/photos/REF1", "authorAttributions": [{"displayName": "Asha K", "uri": "https://maps.google.com/contrib/1"}]}]
    return item


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1000), (10, 90, 60)).save(buf, "JPEG")
    return buf.getvalue()


def mock_overpass(elements=()):
    return respx.post(OVERPASS).mock(return_value=httpx.Response(200, json={"elements": list(elements)}))


def mock_google(*places):
    return respx.post(SEARCH).mock(return_value=httpx.Response(200, json={"places": list(places)}))


async def nearby(client, **extra):
    res = await client.get("/api/masjids/nearby", params={"lat": LAT, "lng": LNG, "radius_km": 3, **extra})
    assert res.status_code == 200, res.text
    return res.json()["masjids"]


async def rows(session, sql="SELECT * FROM masjids ORDER BY id"):
    return (await session.execute(text(sql))).mappings().all()


# ---------- disabled by default ----------
@respx.mock
async def test_disabled_without_a_key_makes_no_google_calls(client, session):
    mock_overpass([node(1, LAT + 0.001, LNG, "Near Masjid")])
    google_route = mock_google(gplace())
    masjids = await nearby(client)
    assert [m["name"] for m in masjids] == ["Near Masjid"]
    assert google_route.call_count == 0
    assert masjids[0]["photo_credit"] is None
    assert (await client.get(f"/api/masjids/{masjids[0]['id']}/photo")).status_code == 404
    assert (await client.get(f"/api/masjids/{masjids[0]['id']}")).json()["google_attribution"] is False


def test_disabled_service_is_inert(tmp_path):
    assert GooglePlacesService(Settings(google_places_api_key="  ")).enabled is False


# ---------- request shape ----------
@respx.mock
async def test_search_request_uses_header_key_minimal_mask_and_mosque_type(client, google):
    mock_overpass()
    route = mock_google()
    await nearby(client)
    request = route.calls[0].request
    assert request.headers["x-goog-api-key"] == KEY and KEY not in str(request.url)
    assert request.headers["x-goog-fieldmask"] == FIELD_MASK
    body = json.loads(request.content)
    assert body["includedTypes"] == ["mosque"] and body["rankPreference"] == "DISTANCE" and body["maxResultCount"] == 20
    circle = body["locationRestriction"]["circle"]
    lat0, lng0 = cell_center(LAT, LNG, 0.02)
    # Google only ever sees the centre of the grid cell, never the user's exact position.
    assert circle["center"] == {"latitude": lat0, "longitude": lng0} and (lat0, lng0) != (LAT, LNG)
    assert circle["radius"] == 5000.0
    assert str(LAT) not in request.content.decode() and str(LNG) not in request.content.decode()


def test_parse_places_skips_incomplete_entries_and_bad_photo_refs():
    good = gplace()
    bad = {"id": "x", "displayName": {"text": "No location"}}
    weird_photo = gplace(pid="p2")
    weird_photo["photos"][0]["name"] = "../../etc/passwd"
    unsafe_link = gplace(pid="p3")
    unsafe_link["photos"][0]["authorAttributions"][0]["uri"] = "javascript:alert(1)"
    parsed = {p.place_id: p for p in parse_places({"places": [good, bad, weird_photo, unsafe_link]})}
    assert set(parsed) == {"gp1", "p2", "p3"}
    assert parsed["gp1"].photo_credit == {"name": "Asha K", "uri": "https://maps.google.com/contrib/1"}
    assert parsed["p2"].photo_ref is None
    assert parsed["p3"].photo_credit["uri"] is None
    assert parse_places({}) == []


# ---------- merging with OSM ----------
@respx.mock
async def test_matching_masjid_is_linked_and_only_gaps_are_filled(client, google, session):
    mock_overpass([node(1, LAT + NEAR, LNG, "Aqsa Masjid", phone="+91 99999 00000")])
    mock_google(gplace(name="Masjid-e-Aqsa"))
    masjids = await nearby(client)
    assert len(masjids) == 1  # merged, not duplicated
    row = (await rows(session))[0]
    assert row["name"] == "Aqsa Masjid" and row["source"] == "osm"
    assert row["google_place_id"] == "gp1"
    assert row["phone"] == "+91 99999 00000"  # OSM value kept
    assert row["address"] == "1-2-3 Main Rd, Hyderabad"  # gap filled
    assert row["photo_url"] == f"/api/masjids/{row['id']}/photo" and row["google_photo_ref"] == PHOTO_REF


@respx.mock
async def test_distant_same_name_is_a_separate_masjid(client, google, session):
    mock_overpass([node(1, LAT + 0.002, LNG, "Masjid-e-Aqsa")])  # ~220 m away
    mock_google(gplace(name="Masjid-e-Aqsa"))
    masjids = await nearby(client)
    assert sorted(m["name"] for m in masjids) == ["Masjid-e-Aqsa", "Masjid-e-Aqsa"]
    assert {r["source"] for r in await rows(session)} == {"osm", "google"}


@respx.mock
async def test_close_masjids_with_different_names_stay_separate(client, google, session):
    mock_overpass([node(1, LAT + NEAR, LNG, "Bilal Masjid")])
    mock_google(gplace(name="Hamza Mosque"))
    assert len(await nearby(client)) == 2


@respx.mock
async def test_unnamed_osm_masjid_nearby_is_matched(client, google, session):
    mock_overpass([{"type": "node", "id": 1, "lat": LAT + NEAR, "lon": LNG, "tags": {}}])  # becomes "Masjid"
    mock_google(gplace(name="Masjid-e-Aqsa"))
    assert len(await nearby(client)) == 1
    assert (await rows(session))[0]["google_place_id"] == "gp1"


@respx.mock
async def test_name_in_another_script_matches_only_when_almost_the_same_spot(client, google, session):
    mock_overpass([node(1, LAT + 0.0001, LNG, "మస్జిద్ ఎ అక్సా")])  # ~11 m, Telugu name
    mock_google(gplace(name="Masjid-e-Aqsa"))
    assert len(await nearby(client)) == 1
    assert names_match("మస్జిద్", "Masjid Aqsa", 40) is False


@respx.mock
async def test_google_only_place_is_added_with_source_google(client, google, session):
    mock_overpass()
    mock_google(gplace(name="Only On Google", lat=LAT + 0.004))
    masjids = await nearby(client)
    assert [m["name"] for m in masjids] == ["Only On Google"]
    row = (await rows(session))[0]
    assert row["source"] == "google" and row["osm_id"] is None and row["google_place_id"] == "gp1"
    assert masjids[0]["photo_credit"] == {"name": "Asha K", "uri": "https://maps.google.com/contrib/1"}


@respx.mock
async def test_second_google_listing_of_the_same_masjid_is_skipped(client, google, session):
    mock_overpass()
    mock_google(gplace(pid="gp1", name="Aqsa Masjid"), gplace(pid="gp2", name="Masjid Aqsa", lat=LAT + NEAR))
    assert len(await nearby(client)) == 1
    assert [r["google_place_id"] for r in await rows(session)] == ["gp1"]


@respx.mock
async def test_fill_contact_off_copies_nothing_but_the_place_id(tmp_path, client, session):
    service = make_service(tmp_path, google_places_fill_contact=False)
    app.dependency_overrides[get_google_places] = lambda: service
    try:
        mock_overpass([node(1, LAT + NEAR, LNG, "Aqsa Masjid")])
        mock_google(gplace())
        await nearby(client)
    finally:
        app.dependency_overrides.pop(get_google_places, None)
    row = (await rows(session))[0]
    assert row["google_place_id"] == "gp1" and row["address"] is None and row["phone"] is None


@respx.mock
async def test_organiser_uploaded_photo_is_never_replaced(client, google, session):
    mock_overpass([node(1, LAT + NEAR, LNG, "Aqsa Masjid")])
    route = mock_google()
    await nearby(client)  # imports the OSM masjid first (Google returns nothing yet)
    await session.execute(text("UPDATE masjids SET photo_url = '/uploads/masjids/own.jpg'"))
    await session.execute(text("DELETE FROM fetched_areas WHERE source = 'google'"))
    await session.commit()
    route.return_value = httpx.Response(200, json={"places": [gplace()]})
    masjids = await nearby(client)
    assert masjids[0]["photo_url"] == "/uploads/masjids/own.jpg" and masjids[0]["photo_credit"] is None


# ---------- caching, refresh and idempotency ----------
@respx.mock
async def test_covered_area_is_not_queried_again_and_stale_area_refreshes_without_duplicates(client, google, session):
    mock_overpass([node(1, LAT + NEAR, LNG, "Aqsa Masjid")])
    route = mock_google(gplace())
    await nearby(client)
    await nearby(client, lat=LAT + 0.004, lng=LNG + 0.004)  # a few hundred metres away, same grid cell
    await nearby(client, radius_km=10)
    assert route.call_count == 1
    await session.execute(text("UPDATE fetched_areas SET fetched_at = now() - interval '31 days' WHERE source = 'google'"))
    await session.commit()
    await nearby(client)
    assert route.call_count == 2
    assert len(await rows(session)) == 1


@respx.mock
async def test_google_and_osm_coverage_do_not_mask_each_other(client, google, session):
    overpass = mock_overpass([node(1, LAT + 0.001, LNG, "Near Masjid")])
    mock_google()
    await nearby(client)
    await session.execute(text("UPDATE fetched_areas SET fetched_at = now() - interval '31 days' WHERE source = 'osm'"))
    await session.commit()
    await nearby(client)
    assert overpass.call_count == 2  # the fresh Google area did not count as fresh OSM data


# ---------- failure handling ----------
@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(500), httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED"}}), httpx.Response(200, text="not json")])
async def test_google_failure_leaves_osm_results_and_retries_later(client, google, session, response):
    mock_overpass([node(1, LAT + 0.001, LNG, "Near Masjid")])
    route = respx.post(SEARCH).mock(return_value=response)
    assert [m["name"] for m in await nearby(client)] == ["Near Masjid"]
    assert [a["source"] for a in await rows(session, "SELECT source FROM fetched_areas")] == ["osm"]
    await nearby(client)
    assert route.call_count == 2  # nothing was recorded as fetched, so it tries again


@respx.mock
async def test_google_timeout_is_swallowed(client, google):
    mock_overpass([node(1, LAT + 0.001, LNG, "Near Masjid")])
    respx.post(SEARCH).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert len(await nearby(client)) == 1


@respx.mock
async def test_google_still_works_when_overpass_is_down(client, google):
    respx.post(OVERPASS).mock(return_value=httpx.Response(502))
    mock_google(gplace(name="Google Masjid"))
    assert [m["name"] for m in await nearby(client)] == ["Google Masjid"]


@respx.mock
async def test_daily_search_budget_caps_paid_calls(tmp_path, client):
    service = make_service(tmp_path, google_places_max_searches_per_day=1)
    app.dependency_overrides[get_google_places] = lambda: service
    try:
        mock_overpass()
        route = mock_google()
        await nearby(client)
        await nearby(client, lat=LAT + 1)  # a different grid cell, so it would need another paid call
        assert route.call_count == 1
    finally:
        app.dependency_overrides.pop(get_google_places, None)


# ---------- photo proxy ----------
@respx.mock
async def test_photo_proxy_serves_and_caches_and_never_exposes_the_key(client, google):
    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    media = respx.get(MEDIA).mock(return_value=httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"}))

    first = await client.get(masjid["photo_url"])
    assert first.status_code == 200 and first.headers["content-type"] == "image/jpeg"
    assert "max-age" in first.headers["cache-control"]
    with Image.open(io.BytesIO(first.content)) as img:
        assert img.format == "JPEG" and img.width <= 1000
    request = media.calls[0].request
    assert request.headers["x-goog-api-key"] == KEY and KEY not in str(request.url)
    assert dict(request.url.params) == {"maxWidthPx": "1000"}

    second = await client.get(masjid["photo_url"])
    assert second.content == first.content and media.call_count == 1  # served from the disk cache

    for response in (first, second, await client.get(f"/api/masjids/{masjid['id']}")):
        assert KEY not in response.text and KEY not in str(response.headers)


@respx.mock
async def test_photo_proxy_refetches_after_the_cache_expires(client, google, tmp_path):
    import os
    import time

    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    media = respx.get(MEDIA).mock(return_value=httpx.Response(200, content=jpeg()))
    await client.get(masjid["photo_url"])
    for f in (tmp_path / "gcache").glob("*.jpg"):
        old = time.time() - 31 * 86400
        os.utime(f, (old, old))
    await client.get(masjid["photo_url"])
    assert media.call_count == 2


@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(403), httpx.Response(200, content=b"<html>not an image</html>")])
async def test_photo_proxy_reports_502_when_google_fails_and_caches_nothing(client, google, tmp_path, response):
    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    respx.get(MEDIA).mock(return_value=response)
    assert (await client.get(masjid["photo_url"])).status_code == 502
    assert not list((tmp_path / "gcache").glob("*.jpg"))


@respx.mock
async def test_photo_proxy_404_without_a_reference(client, google):
    mock_overpass([node(1, LAT + 0.001, LNG, "Near Masjid")])
    mock_google()
    masjid = (await nearby(client))[0]
    assert (await client.get(f"/api/masjids/{masjid['id']}/photo")).status_code == 404


@respx.mock
async def test_photo_proxy_follows_google_redirect(client, google):
    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    respx.get(MEDIA).mock(return_value=httpx.Response(302, headers={"location": "https://lh3.googleusercontent.com/abc"}))
    respx.get("https://lh3.googleusercontent.com/abc").mock(return_value=httpx.Response(200, content=jpeg()))
    assert (await client.get(masjid["photo_url"])).status_code == 200


@respx.mock
async def test_turning_the_feature_off_hides_google_photos_but_keeps_everything_else(client, google, session):
    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    assert masjid["photo_url"] and masjid["photo_credit"]
    app.dependency_overrides.pop(get_google_places, None)  # back to the real, key-less service
    again = (await nearby(client))[0]
    assert again["name"] == masjid["name"] and again["photo_url"] is None and again["photo_credit"] is None
    detail = (await client.get(f"/api/masjids/{masjid['id']}")).json()
    assert detail["photo_url"] is None and detail["google_attribution"] is False
    assert (await client.get(f"/api/masjids/{masjid['id']}/photo")).status_code == 404


@respx.mock
async def test_detail_shows_google_attribution_when_linked(client, google):
    mock_overpass()
    mock_google(gplace())
    masjid = (await nearby(client))[0]
    detail = (await client.get(f"/api/masjids/{masjid['id']}")).json()
    assert detail["google_attribution"] is True and detail["photo_credit"]["name"] == "Asha K"


# ---------- name matching ----------
@pytest.mark.parametrize(
    "a,b,close",
    [
        ("Masjid-e-Aqsa", "Aqsa Masjid", True),
        ("Jama Masjid", "Jamia Mosque", True),  # nothing but generic words
        ("Noor Masjid", "Noori Masjid", True),
        ("Bilal Masjid", "Hamza Mosque", False),
        ("Masjid Al-Falah", "Masjid Al-Noor", False),
    ],
)
def test_names_match(a, b, close):
    assert names_match(a, b, 30) is close


def test_anything_within_15_metres_is_the_same_building():
    assert names_match("Mecca Masjid", "Makkah Masjid", 10) is True
    assert names_match("Mecca Masjid", "Makkah Masjid", 30) is False


def test_cell_center_is_stable_inside_a_cell():
    assert cell_center(17.381, 78.481, 0.02) == cell_center(17.399, 78.499, 0.02) == (17.39, 78.49)
    assert cell_center(17.381, 78.481, 0.02) != cell_center(17.401, 78.481, 0.02)
