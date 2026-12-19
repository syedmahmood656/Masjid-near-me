import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.config import get_settings

YEAR = dt.datetime.now(ZoneInfo(get_settings().app_timezone)).year


@pytest.fixture
async def masjid_id(session) -> int:
    row = await session.execute(
        text(
            "INSERT INTO masjids (name, location, source) VALUES "
            "('Test Masjid', ST_SetSRID(ST_MakePoint(78.47, 17.36), 4326)::geography, 'manual') RETURNING id"
        )
    )
    await session.commit()
    return row.scalar_one()


async def test_masjid_without_timings(client, masjid_id):
    body = (await client.get(f"/api/masjids/{masjid_id}/timings")).json()
    assert body["has_timings"] is False
    assert [d["prayer"] for d in body["daily"]] == ["fajr", "dhuhr", "asr", "maghrib", "isha"]
    assert all(d["azaan_time"] is None and d["jamaat_time"] is None for d in body["daily"])
    assert body["jumuah"] == [] and body["eid"] == []
    assert body["daily_updated_at"] is None and body["timezone"] == "Asia/Kolkata"


async def test_unknown_masjid_is_404(client):
    assert (await client.get("/api/masjids/424242/timings")).status_code == 404


async def test_daily_partial_entries_are_returned_in_prayer_order(client, session, masjid_id):
    await session.execute(
        text(
            "INSERT INTO azaan_jamaat_timings (masjid_id, prayer, azaan_time, jamaat_time) VALUES "
            "(:m, 'isha', '19:40', '20:00'), (:m, 'fajr', '05:00', NULL)"
        ),
        {"m": masjid_id},
    )
    await session.commit()
    body = (await client.get(f"/api/masjids/{masjid_id}/timings")).json()
    by = {d["prayer"]: d for d in body["daily"]}
    assert by["fajr"] == {"prayer": "fajr", "azaan_time": "05:00", "jamaat_time": None}
    assert by["isha"]["jamaat_time"] == "20:00"
    assert by["asr"]["azaan_time"] is None
    assert body["has_timings"] is True and body["daily_updated_at"] is not None


async def test_jumuah_shifts_ordered_with_notes(client, session, masjid_id):
    await session.execute(
        text(
            "INSERT INTO jumuah_timings (masjid_id, shift, khutbah_time, jamaat_time, notes) VALUES "
            "(:m, 2, '13:45', '14:15', 'Urdu'), (:m, 1, '12:45', '13:15', 'Telugu')"
        ),
        {"m": masjid_id},
    )
    await session.commit()
    body = (await client.get(f"/api/masjids/{masjid_id}/timings")).json()
    assert [(s["shift"], s["jamaat_time"], s["notes"]) for s in body["jumuah"]] == [
        (1, "13:15", "Telugu"),
        (2, "14:15", "Urdu"),
    ]
    assert body["has_timings"] is True  # Jumu'ah alone counts


async def test_eid_limited_to_current_and_upcoming_year(client, session, masjid_id):
    await session.execute(
        text(
            "INSERT INTO eid_timings (masjid_id, eid_type, year, jamaat_time, location_note) VALUES "
            "(:m, 'adha', :y, '07:30', 'Eidgah ground'), (:m, 'fitr', :y, '08:00', NULL), "
            "(:m, 'fitr', :y1, '08:15', NULL), (:m, 'fitr', :y0, '08:00', NULL), (:m, 'fitr', :y2, '08:00', NULL)"
        ),
        {"m": masjid_id, "y": YEAR, "y1": YEAR + 1, "y0": YEAR - 1, "y2": YEAR + 2},
    )
    await session.commit()
    eid = (await client.get(f"/api/masjids/{masjid_id}/timings")).json()["eid"]
    assert [(e["year"], e["eid_type"]) for e in eid] == [(YEAR, "adha"), (YEAR, "fitr"), (YEAR + 1, "fitr")]
    assert eid[0]["location_note"] == "Eidgah ground" and eid[0]["jamaat_time"] == "07:30"


async def test_only_stale_eid_means_no_timings(client, session, masjid_id):
    await session.execute(
        text("INSERT INTO eid_timings (masjid_id, eid_type, year, jamaat_time) VALUES (:m, 'fitr', :y, '08:00')"),
        {"m": masjid_id, "y": YEAR - 3},
    )
    await session.commit()
    body = (await client.get(f"/api/masjids/{masjid_id}/timings")).json()
    assert body["eid"] == [] and body["has_timings"] is False
