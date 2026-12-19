from sqlalchemy import text

import httpx
import respx

import json

import pytest

from app.cli import DEMO_PREFIX, check_overpass, import_csv, import_osm_file, refetch, remove_demo, seed_demo
from app.config import get_settings


async def count(session, where="true"):
    return (await session.execute(text(f"SELECT count(*) FROM masjids WHERE {where}"))).scalar_one()


async def test_seed_demo_is_idempotent_and_removable(session, make_masjid):
    real = await make_masjid("Real Masjid")
    assert await seed_demo(session) == 8
    assert await seed_demo(session) == 0
    assert await count(session, f"name LIKE '{DEMO_PREFIX}%'") == 8
    assert (await session.execute(text("SELECT count(*) FROM azaan_jamaat_timings"))).scalar_one() == 10  # two cities x five prayers
    assert await remove_demo(session) == 8
    assert await count(session) == 1 and real  # the real masjid is untouched


async def test_import_csv_validates_dedupes_and_handles_excel_bom(session, tmp_path, make_masjid):
    await make_masjid("Existing Masjid", lat=18.4386, lng=79.1288)
    path = tmp_path / "masjids.csv"
    path.write_text(
        "\ufeffName,Lat,Lng,Address,City,Phone\n"
        "Masjid One,18.44,79.13,Main Road,Karimnagar,+91 98765 43210\n"
        "existing masjid,18.4386,79.1288,,,\n"           # same name, same spot -> duplicate
        "Masjid Two,not-a-number,79.1,,,\n"              # bad latitude
        "X,18.4,79.1,,,\n"                               # name too short
        "Masjid Three,95,79.1,,,\n"                      # latitude out of range
        "Masjid Four,18.5,79.2,,,call me\n",             # bad phone
        encoding="utf-8",
    )
    dry = await import_csv(session, str(path), dry_run=True)
    assert (dry.added, dry.skipped_duplicates, len(dry.errors)) == (1, 1, 4)
    assert await count(session) == 1  # dry run wrote nothing
    report = await import_csv(session, str(path))
    assert report.added == 1 and any("Row 4" in e for e in report.errors)
    row = (await session.execute(text("SELECT source, city, phone FROM masjids WHERE name = 'Masjid One'"))).one()
    assert tuple(row) == ("manual", "Karimnagar", "+91 98765 43210")


async def test_import_csv_requires_the_right_header(session, tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("title,latitude\nA,1\n")
    assert (await import_csv(session, str(path))).errors == ["Header row must contain at least: name, lat, lng"]


async def test_refetch_clears_cached_areas(session):
    await session.execute(text("INSERT INTO fetched_areas (center, radius_m) VALUES (ST_SetSRID(ST_MakePoint(78,17),4326)::geography, 5000)"))
    await session.commit()
    assert await refetch(session) == 1


@respx.mock
async def test_check_overpass_explains_each_failure_mode():
    url = get_settings().overpass_url
    respx.post(url).mock(return_value=httpx.Response(429))
    report = "\n".join(await check_overpass(17.38, 78.48))
    assert "HTTP 429" in report and "rate limited" in report and "Database:" in report

    respx.post(url).mock(return_value=httpx.Response(200, json={"elements": [], "remark": "runtime error: Query timed out"}))
    assert "reported a problem" in "\n".join(await check_overpass(17.38, 78.48))

    respx.post(url).mock(side_effect=httpx.ConnectError("no route"))
    assert "cannot connect" in "\n".join(await check_overpass(17.38, 78.48))

    respx.post(url).mock(return_value=httpx.Response(200, json={"elements": [{"type": "node", "id": 1, "lat": 17.38, "lon": 78.48, "tags": {"name": "Test Masjid"}}]}))
    ok = "\n".join(await check_overpass(17.38, 78.48))
    assert "[ OK ]" in ok and "1 masjids" in ok and "Test Masjid" in ok


@respx.mock
async def test_check_overpass_shows_what_a_failing_server_actually_said():
    url = get_settings().overpass_url
    respx.post(url).mock(return_value=httpx.Response(502, text="<html>\n<h1>502 Bad Gateway</h1>\n</html>"))
    report = "\n".join(await check_overpass(17.38, 78.48))
    assert "HTTP 502" in report and "502 Bad Gateway" in report and "bad gateway" in report
    assert "Next steps" in report and "Importing from a file" in report  # tells the user what to do when nothing works

    respx.post(url).mock(return_value=httpx.Response(200, text="<html>Rate limit page</html>", headers={"content-type": "text/html"}))
    report = "\n".join(await check_overpass(17.38, 78.48))
    assert "reply was not JSON (text/html" in report and "Rate limit page" in report


OSM_FILE = {
    "elements": [
        {"type": "node", "id": 1, "lat": 18.44, "lon": 79.13, "tags": {"name": "Jama Masjid", "addr:city": "Karimnagar"}},
        {"type": "way", "id": 2, "center": {"lat": 18.45, "lon": 79.14}, "tags": {"name": "Masjid-e-Noor", "phone": "+91 99999 11111"}},
        {"type": "node", "id": 3, "lat": 18.46, "lon": 79.15, "tags": {}},
        {"type": "way", "id": 4},  # no coordinates: ignored
    ]
}


async def test_import_osm_file_is_repeatable_and_keeps_manual_edits(session, tmp_path):
    path = tmp_path / "telangana.json"
    path.write_text(json.dumps(OSM_FILE), encoding="utf-8")
    first = await import_osm_file(session, str(path))
    assert (first.found, first.added, first.skipped) == (3, 3, 0)
    await session.execute(text("UPDATE masjids SET name = 'Edited by admin' WHERE osm_id = 'node/1'"))
    await session.commit()
    again = await import_osm_file(session, str(path))
    assert (again.found, again.added, again.skipped) == (3, 0, 3)
    row = (await session.execute(text("SELECT name, source, city FROM masjids WHERE osm_id = 'node/1'"))).one()
    assert tuple(row) == ("Edited by admin", "osm", "Karimnagar")


async def test_import_osm_file_rejects_the_wrong_kind_of_file(session, tmp_path):
    xml = tmp_path / "export.osm"
    xml.write_text("<?xml version='1.0'?><osm></osm>")
    with pytest.raises(ValueError, match="not a JSON file"):
        await import_osm_file(session, str(xml))
    other = tmp_path / "other.json"
    other.write_text('{"hello": 1}')
    with pytest.raises(ValueError, match="Overpass result"):
        await import_osm_file(session, str(other))


async def test_import_osm_file_warns_about_truncated_exports(session, tmp_path):
    path = tmp_path / "partial.json"
    path.write_text(json.dumps({**OSM_FILE, "remark": "runtime error: Query timed out"}))
    report = await import_osm_file(session, str(path))
    assert report.added == 3 and "may be incomplete" in report.warning
