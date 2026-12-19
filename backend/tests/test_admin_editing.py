import datetime as dt
import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import text

from app.config import get_settings
from app.services.timings import current_year
from tests.conftest import assign, auth, make_masjid, make_user

YEAR = current_year()


@pytest.fixture
async def ctx(client, session):
    org = await make_user(session, "org@example.org")
    mid = await make_masjid(session, "Editable Masjid")
    await assign(session, org.id, mid)
    return {"id": mid, "org": org, "h": await auth(client, "org@example.org"), "base": f"/api/admin/masjids/{mid}"}


def png(size=(3000, 2000), mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, (30, 120, 90)).save(buf, "PNG")
    return buf.getvalue()


# ---------- daily ----------
async def test_save_daily_timings_is_visible_publicly_and_audited(client, session, ctx):
    body = {"timings": [
        {"prayer": "fajr", "azaan_time": "05:00", "jamaat_time": "05:20"},
        {"prayer": "isha", "azaan_time": "19:40:30", "jamaat_time": "20:00"},
    ]}
    res = await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json=body)
    assert res.status_code == 200
    public = (await client.get(f"/api/masjids/{ctx['id']}/timings")).json()
    by = {d["prayer"]: d for d in public["daily"]}
    assert by["fajr"]["jamaat_time"] == "05:20" and by["isha"]["azaan_time"] == "19:40"  # seconds dropped
    assert by["asr"]["azaan_time"] is None and public["daily_updated_at"] is not None
    who = (await session.execute(text("SELECT DISTINCT updated_by FROM azaan_jamaat_timings"))).scalars().all()
    assert who == [ctx["org"].id]


async def test_omitted_prayers_are_kept_and_empty_prayers_are_cleared(client, ctx):
    full = {"timings": [{"prayer": "fajr", "azaan_time": "05:00", "jamaat_time": "05:20"},
                        {"prayer": "asr", "azaan_time": "16:00", "jamaat_time": "16:30"}]}
    await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json=full)
    res = await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json={"timings": [{"prayer": "asr"}]})
    by = {d["prayer"]: d for d in res.json()["daily"]}
    assert by["fajr"]["jamaat_time"] == "05:20"  # untouched
    assert by["asr"]["azaan_time"] is None and by["asr"]["jamaat_time"] is None  # cleared


async def test_resaving_unchanged_times_refreshes_last_updated(client, ctx):
    body = {"timings": [{"prayer": "fajr", "azaan_time": "05:00", "jamaat_time": "05:20"}]}
    first = (await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json=body)).json()["daily_updated_at"]
    second = (await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json=body)).json()["daily_updated_at"]
    assert dt.datetime.fromisoformat(second) > dt.datetime.fromisoformat(first)


@pytest.mark.parametrize(
    "body",
    [
        {"timings": [{"prayer": "fajr", "azaan_time": "05:30", "jamaat_time": "05:10"}]},  # jamaat before azaan
        {"timings": [{"prayer": "fajr"}, {"prayer": "fajr"}]},  # duplicate prayer
        {"timings": [{"prayer": "tahajjud", "azaan_time": "03:00"}]},  # unknown prayer
        {"timings": [{"prayer": "fajr", "azaan_time": "25:00"}]},  # not a time
        {"timings": [{"prayer": "fajr", "azaan_time": "05:00+05:30"}]},  # timezone offsets are rejected
        {"timings": []},
    ],
)
async def test_invalid_daily_timings_are_rejected(client, ctx, body):
    assert (await client.put(f"{ctx['base']}/timings", headers=ctx["h"], json=body)).status_code == 422


# ---------- jumu'ah ----------
async def test_jumuah_shifts_are_replaced_in_order(client, ctx):
    two = {"shifts": [{"khutbah_time": "13:00", "jamaat_time": "13:30", "notes": "Urdu"},
                      {"jamaat_time": "14:15", "notes": "  Telugu  "}]}
    res = (await client.put(f"{ctx['base']}/jumuah", headers=ctx["h"], json=two)).json()
    assert [(s["shift"], s["jamaat_time"], s["notes"]) for s in res["jumuah"]] == [(1, "13:30", "Urdu"), (2, "14:15", "Telugu")]
    one = (await client.put(f"{ctx['base']}/jumuah", headers=ctx["h"], json={"shifts": two["shifts"][:1]})).json()
    assert len(one["jumuah"]) == 1
    none = (await client.put(f"{ctx['base']}/jumuah", headers=ctx["h"], json={"shifts": []})).json()
    assert none["jumuah"] == []


@pytest.mark.parametrize("shifts", [[{"notes": "no times"}], [{"khutbah_time": "13:30", "jamaat_time": "13:00"}], [{"jamaat_time": "13:00"}] * 6])
async def test_invalid_jumuah_is_rejected(client, ctx, shifts):
    assert (await client.put(f"{ctx['base']}/jumuah", headers=ctx["h"], json={"shifts": shifts})).status_code == 422


# ---------- eid ----------
async def test_eid_entries_replace_the_visible_years_only(client, session, ctx):
    await session.execute(
        text("INSERT INTO eid_timings (masjid_id, eid_type, year, jamaat_time) VALUES (:m, 'fitr', :y, '08:00')"),
        {"m": ctx["id"], "y": YEAR - 3},
    )
    await session.commit()
    body = {"entries": [
        {"eid_type": "fitr", "year": YEAR, "jamaat_time": "08:00", "location_note": "Eidgah ground"},
        {"eid_type": "adha", "year": YEAR + 1, "takbeer_time": "07:00", "jamaat_time": "07:30"},
    ]}
    res = (await client.put(f"{ctx['base']}/eid", headers=ctx["h"], json=body)).json()
    assert [(e["eid_type"], e["year"]) for e in res["eid"]] == [("fitr", YEAR), ("adha", YEAR + 1)]
    assert res["eid"][0]["location_note"] == "Eidgah ground"
    old = (await session.execute(text("SELECT count(*) FROM eid_timings WHERE year = :y"), {"y": YEAR - 3})).scalar_one()
    assert old == 1  # history outside the editable window is never deleted
    cleared = (await client.put(f"{ctx['base']}/eid", headers=ctx["h"], json={"entries": []})).json()
    assert cleared["eid"] == []


@pytest.mark.parametrize(
    "entries",
    [
        [{"eid_type": "fitr", "year": YEAR + 5, "jamaat_time": "08:00"}],
        [{"eid_type": "fitr", "year": YEAR - 1, "jamaat_time": "08:00"}],
        [{"eid_type": "fitr", "year": YEAR}],  # no time at all
        [{"eid_type": "fitr", "year": YEAR, "jamaat_time": "08:00"}] * 2,  # duplicate
        [{"eid_type": "mawlid", "year": YEAR, "jamaat_time": "08:00"}],
    ],
)
async def test_invalid_eid_is_rejected(client, ctx, entries):
    assert (await client.put(f"{ctx['base']}/eid", headers=ctx["h"], json={"entries": entries})).status_code == 422


# ---------- photo ----------
def upload_path() -> Path:
    return Path(get_settings().upload_dir) / "masjids"


async def test_photo_upload_is_resized_reencoded_and_served_by_path(client, ctx):
    res = await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("m.png", png(), "image/png")})
    assert res.status_code == 200
    url = res.json()["photo_url"]
    assert url.startswith("/uploads/masjids/masjid-") and url.endswith(".jpg")
    stored = upload_path() / Path(url).name
    with Image.open(stored) as img:
        assert img.format == "JPEG" and max(img.size) == get_settings().photo_max_dimension
    assert (await client.get(f"/api/masjids/{ctx['id']}")).json()["photo_url"] == url


async def test_photo_metadata_is_stripped(client, ctx):
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    Image.new("RGB", (400, 300), "white").save(buf, "JPEG", exif=exif)
    res = await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("p.jpg", buf.getvalue(), "image/jpeg")})
    with Image.open(upload_path() / Path(res.json()["photo_url"]).name) as img:
        assert len(img.getexif()) == 0


async def test_replacing_a_photo_deletes_the_old_file_and_delete_removes_it(client, ctx):
    first = (await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("a.png", png((800, 600)), "image/png")})).json()
    second = (await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("b.png", png((800, 600)), "image/png")})).json()
    assert first["photo_url"] != second["photo_url"]
    assert not (upload_path() / Path(first["photo_url"]).name).exists()
    assert (upload_path() / Path(second["photo_url"]).name).exists()
    gone = await client.delete(f"{ctx['base']}/photo", headers=ctx["h"])
    assert gone.json()["photo_url"] is None
    assert not (upload_path() / Path(second["photo_url"]).name).exists()


async def test_png_with_transparency_is_accepted(client, ctx):
    res = await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("t.png", png((300, 300), "RGBA"), "image/png")})
    assert res.status_code == 200


async def test_oversized_photo_is_413(client, ctx):
    big = b"\x89PNG" + b"0" * (get_settings().max_photo_bytes + 10)
    res = await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": ("big.png", big, "image/png")})
    assert res.status_code == 413


@pytest.mark.parametrize(
    "name,data,ctype",
    [
        ("notes.txt", b"hello world", "text/plain"),
        ("fake.png", b"<html><script>alert(1)</script></html>", "image/png"),  # lying extension and content type
        ("fake.jpg", b"", "image/jpeg"),
        ("anim.gif", (lambda b: (Image.new("P", (10, 10)).save(b, "GIF"), b.getvalue())[1])(io.BytesIO()), "image/gif"),
    ],
)
async def test_non_images_and_unsupported_formats_are_422(client, ctx, name, data, ctype):
    res = await client.post(f"{ctx['base']}/photo", headers=ctx["h"], files={"file": (name, data, ctype)})
    assert res.status_code == 422
    assert not upload_path().exists() or not any(upload_path().iterdir())  # nothing was written
