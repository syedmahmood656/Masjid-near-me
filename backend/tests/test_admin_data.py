import io
import os
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import text

from app.config import get_settings

DAILY_ALL = [{"prayer": p, "azaan_time": a, "jamaat_time": j} for p, a, j in
             [("fajr", "05:00", "05:15"), ("dhuhr", "12:45", "13:15"), ("asr", "16:00", "16:30"), ("maghrib", "18:20", "18:25"), ("isha", "19:40", "20:00")]]


@pytest.fixture
async def org(make_user, make_masjid, assign, login):
    masjid = await make_masjid("Org Masjid")
    uid = await make_user("org@example.org")
    await assign(uid, masjid)
    return {"id": masjid, "uid": uid, "h": await login("org@example.org")}


@pytest.fixture
async def boss(make_user, login):
    await make_user("boss@example.org", role="superadmin")
    return {"h": await login("boss@example.org")}


# ---------------- daily timings ----------------
async def test_timings_saved_and_visible_publicly(client, org):
    res = await client.put(f"/api/admin/masjids/{org['id']}/timings", json={"daily": DAILY_ALL}, headers=org["h"])
    assert res.status_code == 200 and [d["jamaat_time"] for d in res.json()] == ["05:15", "13:15", "16:30", "18:25", "20:00"]
    public = (await client.get(f"/api/masjids/{org['id']}/timings")).json()
    assert public["has_timings"] is True and public["daily"][1]["azaan_time"] == "12:45"


async def test_timings_records_who_updated_and_clearing_removes_the_row(client, org, session):
    mid = org["id"]
    await client.put(f"/api/admin/masjids/{mid}/timings", json={"daily": DAILY_ALL}, headers=org["h"])
    by = (await session.execute(text("SELECT DISTINCT updated_by FROM azaan_jamaat_timings WHERE masjid_id = :m"), {"m": mid})).scalars().all()
    assert by == [org["uid"]]
    cleared = {"daily": [{"prayer": "asr", "azaan_time": None, "jamaat_time": None}]}
    res = await client.put(f"/api/admin/masjids/{mid}/timings", json=cleared, headers=org["h"])
    assert {d["prayer"]: d["jamaat_time"] for d in res.json()}["asr"] is None
    assert (await session.execute(text("SELECT count(*) FROM azaan_jamaat_timings WHERE masjid_id = :m"), {"m": mid})).scalar_one() == 4


async def test_resaving_unchanged_timings_keeps_last_updated(client, org, session):
    mid = org["id"]
    await client.put(f"/api/admin/masjids/{mid}/timings", json={"daily": DAILY_ALL}, headers=org["h"])
    await session.execute(text("UPDATE azaan_jamaat_timings SET updated_at = '2020-01-01 00:00+00'"))
    await session.commit()
    await client.put(f"/api/admin/masjids/{mid}/timings", json={"daily": DAILY_ALL}, headers=org["h"])
    stamps = (await session.execute(text("SELECT DISTINCT extract(year from updated_at) FROM azaan_jamaat_timings"))).scalars().all()
    assert stamps == [2020]  # untouched rows keep their old "Last updated" date
    changed = [{**DAILY_ALL[0], "jamaat_time": "05:20"}]
    await client.put(f"/api/admin/masjids/{mid}/timings", json={"daily": changed}, headers=org["h"])
    years = dict((await session.execute(text("SELECT prayer, extract(year from updated_at) FROM azaan_jamaat_timings"))).all())
    assert years["fajr"] != 2020 and years["dhuhr"] == 2020


@pytest.mark.parametrize("payload", [
    {"daily": [{"prayer": "tahajjud", "azaan_time": "03:00"}]},
    {"daily": [{"prayer": "fajr", "azaan_time": "25:00"}]},
    {"daily": [{"prayer": "fajr", "azaan_time": "five o'clock"}]},
    {"daily": [{"prayer": "fajr", "azaan_time": "05:00"}, {"prayer": "fajr", "azaan_time": "05:05"}]},
    {"daily": []},
    {"daily": [{"prayer": p} for p in ["fajr", "dhuhr", "asr", "maghrib", "isha", "fajr"]]},
    {},
])
async def test_invalid_timings_are_rejected(client, org, payload):
    assert (await client.put(f"/api/admin/masjids/{org['id']}/timings", json=payload, headers=org["h"])).status_code == 422


async def test_seconds_are_dropped(client, org):
    res = await client.put(f"/api/admin/masjids/{org['id']}/timings", json={"daily": [{"prayer": "fajr", "azaan_time": "05:00:42", "jamaat_time": "05:15"}]}, headers=org["h"])
    assert res.json()[0]["azaan_time"] == "05:00"


# ---------------- jumuah ----------------
async def test_jumuah_replace_renumber_and_clear(client, org):
    url = f"/api/admin/masjids/{org['id']}/jumuah"
    shifts = [{"khutbah_time": "13:45", "jamaat_time": "14:15", "notes": "  Urdu "}, {"jamaat_time": "13:15", "notes": ""}]
    res = (await client.put(url, json={"shifts": shifts}, headers=org["h"])).json()
    assert [(s["shift"], s["jamaat_time"], s["notes"]) for s in res] == [(1, "14:15", "Urdu"), (2, "13:15", None)]
    assert (await client.put(url, json={"shifts": []}, headers=org["h"])).json() == []
    public = (await client.get(f"/api/masjids/{org['id']}/timings")).json()
    assert public["jumuah"] == []


@pytest.mark.parametrize("shifts", [[{"notes": "no times"}], [{"jamaat_time": "13:00"}] * 6, [{"jamaat_time": "13:00", "notes": "x" * 201}]])
async def test_invalid_jumuah_rejected(client, org, shifts):
    assert (await client.put(f"/api/admin/masjids/{org['id']}/jumuah", json={"shifts": shifts}, headers=org["h"])).status_code == 422


# ---------------- eid ----------------
async def test_eid_replace_and_validation(client, org):
    url = f"/api/admin/masjids/{org['id']}/eid"
    ok = {"entries": [{"eid_type": "adha", "year": 2027, "jamaat_time": "07:30", "location_note": "Eidgah"}, {"eid_type": "fitr", "year": 2026, "takbeer_time": "07:00"}]}
    res = (await client.put(url, json=ok, headers=org["h"])).json()
    assert [(e["year"], e["eid_type"]) for e in res] == [(2026, "fitr"), (2027, "adha")]
    bad = [
        {"entries": [{"eid_type": "fitr", "year": 2026, "jamaat_time": "08:00"}] * 2},  # duplicate
        {"entries": [{"eid_type": "mawlid", "year": 2026, "jamaat_time": "08:00"}]},
        {"entries": [{"eid_type": "fitr", "year": 1999, "jamaat_time": "08:00"}]},
        {"entries": [{"eid_type": "fitr", "year": 2026}]},  # no time
    ]
    for payload in bad:
        assert (await client.put(url, json=payload, headers=org["h"])).status_code == 422


async def test_admin_detail_returns_all_years_for_editing(client, org):
    await client.put(f"/api/admin/masjids/{org['id']}/eid", json={"entries": [{"eid_type": "fitr", "year": 2010, "jamaat_time": "08:00"}]}, headers=org["h"])
    detail = (await client.get(f"/api/admin/masjids/{org['id']}", headers=org["h"])).json()
    assert [e["year"] for e in detail["eid"]] == [2010]  # old entries stay editable here, though the public API hides them


# ---------------- photo ----------------
def image_bytes(size=(200, 100), fmt="PNG", **kw) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "teal").save(buf, fmt, **kw)
    return buf.getvalue()


def stored_path(url: str) -> Path:
    return Path(get_settings().upload_dir) / url.removeprefix("/uploads/")


async def upload(client, org, data, name="p.png", ctype="image/png"):
    return await client.post(f"/api/admin/masjids/{org['id']}/photo", files={"file": (name, data, ctype)}, headers=org["h"])


async def test_photo_is_resized_and_metadata_stripped(client, org):
    big = Image.new("RGB", (3000, 2000), "teal")
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMaker"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (17.0, 23.0, 6.0)
    buf = io.BytesIO(); big.save(buf, "JPEG", exif=exif)
    assert Image.open(io.BytesIO(buf.getvalue())).getexif()  # sanity: the source really had metadata
    res = await upload(client, org, buf.getvalue(), "big.jpg", "image/jpeg")
    saved = Image.open(stored_path(res.json()["photo_url"]))
    assert max(saved.size) == 1280 and saved.format == "JPEG"
    assert len(saved.getexif()) == 0


async def test_photo_orientation_is_baked_in(client, org):
    img = Image.new("RGB", (200, 100), "teal")
    exif = Image.Exif(); exif[0x0112] = 6  # "rotate 90 degrees"
    buf = io.BytesIO(); img.save(buf, "JPEG", exif=exif)
    res = await upload(client, org, buf.getvalue(), "r.jpg", "image/jpeg")
    assert Image.open(stored_path(res.json()["photo_url"])).size == (100, 200)


async def test_transparent_png_and_webp_accepted(client, org):
    rgba = io.BytesIO(); Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(rgba, "PNG")
    assert (await upload(client, org, rgba.getvalue())).status_code == 200
    assert (await upload(client, org, image_bytes(fmt="WEBP"), "p.webp", "image/webp")).status_code == 200


async def test_replacing_a_photo_deletes_the_old_file_and_updates_public_data(client, org):
    first = (await upload(client, org, image_bytes())).json()["photo_url"]
    assert stored_path(first).exists()
    second = (await upload(client, org, image_bytes(size=(80, 80)))).json()["photo_url"]
    assert first != second and not stored_path(first).exists() and stored_path(second).exists()
    assert (await client.get(f"/api/masjids/{org['id']}")).json()["photo_url"] == second
    removed = await client.delete(f"/api/admin/masjids/{org['id']}/photo", headers=org["h"])
    assert removed.json() == {"photo_url": None} and not stored_path(second).exists()


async def test_external_photo_urls_are_never_deleted_from_disk(client, org, session):
    await session.execute(text("UPDATE masjids SET photo_url = 'https://example.org/x.jpg' WHERE id = :m"), {"m": org["id"]})
    await session.commit()
    assert (await client.delete(f"/api/admin/masjids/{org['id']}/photo", headers=org["h"])).status_code == 200


@pytest.mark.parametrize("data,name,ctype,status", [
    (b"just some text, not an image", "x.jpg", "image/jpeg", 422),  # right label, not an image
    (b"GIF89a" + b"\x00" * 50, "x.gif", "image/gif", 415),
    (image_bytes(), "x.png", "application/pdf", 415),
    (b"", "empty.png", "image/png", 422),
    (image_bytes(fmt="GIF"), "x.png", "image/png", 422),  # GIF content disguised as PNG
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 100, "trunc.png", "image/png", 422),  # truncated/corrupt
])
async def test_bad_uploads_rejected(client, org, data, name, ctype, status):
    assert (await upload(client, org, data, name, ctype)).status_code == status
    assert (await client.get(f"/api/masjids/{org['id']}")).json()["photo_url"] is None


async def test_oversized_upload_rejected(client, org):
    huge = image_bytes() + b"\x00" * (get_settings().max_upload_bytes + 10)
    assert (await upload(client, org, huge)).status_code == 413


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_pixel_bomb_rejected(client, org):
    bomb = io.BytesIO(); Image.new("1", (9000, 9000)).save(bomb, "PNG")  # tiny file, 81 megapixels
    assert (await upload(client, org, bomb.getvalue())).status_code == 422


# ---------------- superadmin: masjids ----------------
async def test_superadmin_adds_a_masjid_that_shows_up_publicly(client, boss):
    res = await client.post("/api/admin/masjids", headers=boss["h"], json={
        "name": "  Masjid-e-Test ", "lat": 18.4386, "lng": 79.1288, "city": "Karimnagar", "phone": "+91 98765 43210",
        "facilities": {"wudu": True, "parking": False, "ac": True}})
    assert res.status_code == 201
    body = res.json()
    assert (body["name"], body["source"], body["facilities"]) == ("Masjid-e-Test", "manual", {"wudu": True, "ac": True})
    public = (await client.get(f"/api/masjids/{body['id']}")).json()
    assert (public["lat"], public["lng"], public["city"]) == (18.4386, 79.1288, "Karimnagar")
    nearby = (await client.get("/api/masjids/nearby", params={"lat": 18.4386, "lng": 79.1288, "radius_km": 1})).json()
    assert [m["name"] for m in nearby["masjids"]] == ["Masjid-e-Test"]


@pytest.mark.parametrize("payload", [
    {"name": "A", "lat": 17, "lng": 78},
    {"name": "Fine name", "lat": 91, "lng": 78},
    {"name": "Fine name", "lat": 17, "lng": 181},
    {"name": "Fine name", "lat": 17, "lng": 78, "phone": "call me maybe"},
    {"name": "Fine name", "lat": 17, "lng": 78, "facilities": {"jacuzzi": True}},
    {"name": "Fine name", "lat": 17, "lng": 78, "facilities": {"wudu": "yes"}},
    {"name": "Fine name", "lat": 17},
    {"name": "x" * 256, "lat": 17, "lng": 78},
])
async def test_invalid_masjid_rejected(client, boss, payload):
    assert (await client.post("/api/admin/masjids", json=payload, headers=boss["h"])).status_code == 422


async def test_patch_masjid_partial_update_and_move(client, boss, make_masjid):
    mid = await make_masjid("Old Name")
    res = (await client.patch(f"/api/admin/masjids/{mid}", headers=boss["h"], json={"name": "New Name", "phone": "040 2452 1234", "facilities": {"wheelchair": True}})).json()
    assert (res["name"], res["phone"], res["facilities"]) == ("New Name", "040 2452 1234", {"wheelchair": True})
    res = (await client.patch(f"/api/admin/masjids/{mid}", headers=boss["h"], json={"phone": None, "lat": 17.5, "lng": 78.5})).json()
    assert (res["phone"], res["lat"], res["lng"], res["name"]) == (None, 17.5, 78.5, "New Name")
    assert (await client.patch(f"/api/admin/masjids/{mid}", headers=boss["h"], json={"lat": 17.5})).status_code == 422
    assert (await client.patch("/api/admin/masjids/999999", headers=boss["h"], json={"name": "Nope"})).status_code == 404


async def test_superadmin_search(client, boss, make_masjid):
    for n in ("Masjid Noor", "Masjid Rahmat", "Jama Noor"):
        await make_masjid(n)
    names = lambda r: [m["name"] for m in r.json()["items"]]  # noqa: E731
    assert names(await client.get("/api/admin/masjids", params={"q": "noor"}, headers=boss["h"])) == ["Jama Noor", "Masjid Noor"]
    assert names(await client.get("/api/admin/masjids", params={"q": "%"}, headers=boss["h"])) == []
    page = (await client.get("/api/admin/masjids", params={"limit": 2, "offset": 2}, headers=boss["h"])).json()
    assert page["total"] == 3 and len(page["items"]) == 1


# ---------------- superadmin: users ----------------
async def test_create_organiser_assign_and_organiser_can_work(client, boss, make_masjid):
    mid = await make_masjid("Fresh Masjid")
    created = await client.post("/api/admin/users", headers=boss["h"], json={"email": "  New.Org@Example.org ", "password": "a-strong-passphrase"})
    assert created.status_code == 201 and created.json()["email"] == "new.org@example.org" and created.json()["role"] == "organiser"
    assert "password" not in created.text and "argon2" not in created.text
    uid = created.json()["id"]
    assert (await client.post(f"/api/admin/masjids/{mid}/organisers", json={"user_id": uid}, headers=boss["h"])).status_code == 200
    login = (await client.post("/api/admin/login", json={"email": "new.org@example.org", "password": "a-strong-passphrase"})).json()
    h = {"Authorization": f"Bearer {login['access_token']}"}
    assert (await client.put(f"/api/admin/masjids/{mid}/timings", json={"daily": DAILY_ALL[:1]}, headers=h)).status_code == 200
    users = (await client.get("/api/admin/users", headers=boss["h"])).json()
    assert next(u for u in users if u["id"] == uid)["masjid_ids"] == [mid]


@pytest.mark.parametrize("payload,status", [
    ({"email": "not-an-email", "password": "a-strong-passphrase"}, 422),
    ({"email": "ok@example.org", "password": "short"}, 422),
    ({"email": "ok@example.org", "password": "x" * 129}, 422),
])
async def test_user_validation(client, boss, payload, status):
    assert (await client.post("/api/admin/users", json=payload, headers=boss["h"])).status_code == status


async def test_duplicate_email_is_409_case_insensitively(client, boss, make_user):
    await make_user("taken@example.org")
    res = await client.post("/api/admin/users", json={"email": "TAKEN@example.org", "password": "a-strong-passphrase"}, headers=boss["h"])
    assert res.status_code == 409


async def test_deactivate_reactivate_and_reset_password(client, boss, make_user, login):
    uid = await make_user("org@example.org")
    off = await client.patch(f"/api/admin/users/{uid}", json={"is_active": False}, headers=boss["h"])
    assert off.json()["is_active"] is False
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": "correct-horse-battery"})).status_code == 401
    await client.patch(f"/api/admin/users/{uid}", json={"is_active": True, "password": "brand-new-passphrase"}, headers=boss["h"])
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": "correct-horse-battery"})).status_code == 401
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": "brand-new-passphrase"})).status_code == 200


async def test_superadmins_cannot_be_deactivated_via_the_api(client, boss, make_user):
    other = await make_user("boss2@example.org", role="superadmin")
    assert (await client.patch(f"/api/admin/users/{other}", json={"is_active": False}, headers=boss["h"])).status_code == 400
    me = (await client.get("/api/admin/me", headers=boss["h"])).json()["id"]
    assert (await client.patch(f"/api/admin/users/{me}", json={"is_active": False}, headers=boss["h"])).status_code == 400


async def test_assignment_rules(client, boss, make_user, make_masjid):
    mid, org = await make_masjid("M"), await make_user("org@example.org")
    other_admin = await make_user("boss2@example.org", role="superadmin")
    assert (await client.post(f"/api/admin/masjids/{mid}/organisers", json={"user_id": other_admin}, headers=boss["h"])).status_code == 422
    assert (await client.post(f"/api/admin/masjids/{mid}/organisers", json={"user_id": 99999}, headers=boss["h"])).status_code == 404
    assert (await client.post("/api/admin/masjids/99999/organisers", json={"user_id": org}, headers=boss["h"])).status_code == 404
    for _ in range(2):  # assigning twice is harmless
        assert (await client.post(f"/api/admin/masjids/{mid}/organisers", json={"user_id": org}, headers=boss["h"])).status_code == 200
    assert len((await client.get(f"/api/admin/masjids/{mid}", headers=boss["h"])).json()["organisers"]) == 1
    for _ in range(2):  # and so is unassigning
        assert (await client.delete(f"/api/admin/masjids/{mid}/organisers/{org}", headers=boss["h"])).json() == []
