"""An organiser may edit only the masjids assigned to them, and nothing superadmin-only."""
import pytest

from tests.conftest import assign, auth, make_masjid, make_user

TIMINGS = {"timings": [{"prayer": "fajr", "azaan_time": "05:00", "jamaat_time": "05:20"}]}
JUMUAH = {"shifts": [{"khutbah_time": "13:00", "jamaat_time": "13:30"}]}
EID = {"entries": []}


@pytest.fixture
async def world(session, client):
    org_a = await make_user(session, "a@example.org")
    org_b = await make_user(session, "b@example.org")
    boss = await make_user(session, "boss@example.org", role="superadmin")
    m1, m2 = await make_masjid(session, "Masjid One"), await make_masjid(session, "Masjid Two", lng=78.5)
    await assign(session, org_a.id, m1)
    await assign(session, org_b.id, m2)
    return {
        "m1": m1, "m2": m2, "a": org_a, "b": org_b, "boss": boss,
        "ha": await auth(client, "a@example.org"),
        "hb": await auth(client, "b@example.org"),
        "hboss": await auth(client, "boss@example.org"),
    }


@pytest.mark.parametrize(
    "method,suffix,body",
    [("GET", "", None), ("GET", "/timings", None), ("PUT", "/timings", TIMINGS), ("PUT", "/jumuah", JUMUAH),
     ("PUT", "/eid", EID), ("DELETE", "/photo", None)],
)
async def test_organiser_gets_403_on_another_masjid(client, world, method, suffix, body):
    res = await client.request(method, f"/api/admin/masjids/{world['m2']}{suffix}", headers=world["ha"], json=body)
    assert res.status_code == 403


async def test_organiser_gets_403_on_masjid_that_does_not_exist(client, world):
    res = await client.put("/api/admin/masjids/999999/timings", headers=world["ha"], json=TIMINGS)
    assert res.status_code == 403  # same answer as for someone else's masjid: ids are not revealed


async def test_organiser_photo_upload_to_another_masjid_is_403(client, world):
    files = {"file": ("x.png", b"not even an image", "image/png")}
    res = await client.post(f"/api/admin/masjids/{world['m2']}/photo", headers=world["ha"], files=files)
    assert res.status_code == 403


async def test_failed_write_changes_nothing(client, session, world):
    await client.put(f"/api/admin/masjids/{world['m2']}/timings", headers=world["ha"], json=TIMINGS)
    public = (await client.get(f"/api/masjids/{world['m2']}/timings")).json()
    assert public["has_timings"] is False


async def test_organiser_can_edit_own_masjid(client, world):
    res = await client.put(f"/api/admin/masjids/{world['m1']}/timings", headers=world["ha"], json=TIMINGS)
    assert res.status_code == 200 and res.json()["has_timings"] is True


async def test_superadmin_can_edit_any_masjid_and_404s_on_unknown(client, world):
    ok = await client.put(f"/api/admin/masjids/{world['m2']}/timings", headers=world["hboss"], json=TIMINGS)
    assert ok.status_code == 200
    missing = await client.put("/api/admin/masjids/999999/timings", headers=world["hboss"], json=TIMINGS)
    assert missing.status_code == 404


async def test_organiser_cannot_use_superadmin_endpoints(client, world):
    h, m1 = world["ha"], world["m1"]
    calls = [
        client.get("/api/admin/users", headers=h),
        client.post("/api/admin/users", headers=h, json={"email": "x@example.org", "password": "long-enough-pass"}),
        client.patch(f"/api/admin/users/{world['b'].id}", headers=h, json={"is_active": False}),
        client.post("/api/admin/masjids", headers=h, json={"name": "New", "lat": 17.0, "lng": 78.0}),
        client.patch(f"/api/admin/masjids/{m1}", headers=h, json={"name": "Renamed"}),
        client.get(f"/api/admin/masjids/{m1}/organisers", headers=h),
        client.post(f"/api/admin/masjids/{m1}/organisers", headers=h, json={"user_id": world["b"].id}),
        client.delete(f"/api/admin/masjids/{m1}/organisers/{world['a'].id}", headers=h),
    ]
    for call in calls:
        assert (await call).status_code == 403


async def test_superadmin_endpoints_need_authentication(client, world):
    assert (await client.get("/api/admin/users")).status_code == 401
    assert (await client.put(f"/api/admin/masjids/{world['m1']}/timings", json=TIMINGS)).status_code == 401


async def test_organiser_name_and_location_are_unchanged_after_attempts(client, session, world):
    await client.patch(f"/api/admin/masjids/{world['m1']}", headers=world["ha"], json={"name": "Hijacked"})
    detail = (await client.get(f"/api/masjids/{world['m1']}")).json()
    assert detail["name"] == "Masjid One"


async def test_list_is_scoped_to_the_caller(client, world):
    mine = (await client.get("/api/admin/masjids", headers=world["ha"])).json()
    assert mine["total"] == 1 and [m["name"] for m in mine["items"]] == ["Masjid One"]
    everything = (await client.get("/api/admin/masjids", headers=world["hboss"])).json()
    assert everything["total"] == 2
    found = (await client.get("/api/admin/masjids", headers=world["hboss"], params={"q": "two"})).json()
    assert [m["name"] for m in found["items"]] == ["Masjid Two"]
    # an organiser searching cannot reach masjids outside their assignment
    sneaky = (await client.get("/api/admin/masjids", headers=world["ha"], params={"q": "two"})).json()
    assert sneaky["items"] == []
