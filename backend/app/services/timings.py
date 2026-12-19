import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PRAYERS, AzaanJamaatTiming, EidTiming, JumuahTiming
from app.schemas import DailyTiming, EidEntry, JumuahShift, NextJamaat, TimingsResponse

Row = tuple[str, dt.time | None, dt.time | None]  # prayer, azaan, jamaat


def next_jamaat(rows: list[Row], now: dt.time) -> NextJamaat | None:
    """Earliest jamaat strictly after `now` today, among the entered timings."""
    upcoming = [
        (jamaat, prayer) for prayer, _azaan, jamaat in rows if jamaat is not None and jamaat > now
    ]
    if not upcoming:
        return None
    jamaat, prayer = min(upcoming, key=lambda x: (x[0], PRAYERS.index(x[1])))
    return NextJamaat(prayer=prayer, time=jamaat.strftime("%H:%M"))


async def summarise_timings(
    session: AsyncSession, masjid_ids: list[int]
) -> dict[int, tuple[bool, NextJamaat | None]]:
    """For each masjid: (has any entered azaan/jamaat time, next upcoming jamaat today)."""
    if not masjid_ids:
        return {}
    result = await session.execute(
        select(
            AzaanJamaatTiming.masjid_id,
            AzaanJamaatTiming.prayer,
            AzaanJamaatTiming.azaan_time,
            AzaanJamaatTiming.jamaat_time,
        ).where(AzaanJamaatTiming.masjid_id.in_(masjid_ids))
    )
    grouped: dict[int, list[Row]] = {}
    for masjid_id, prayer, azaan, jamaat in result:
        grouped.setdefault(masjid_id, []).append((prayer, azaan, jamaat))

    now = dt.datetime.now(ZoneInfo(get_settings().app_timezone)).time().replace(tzinfo=None)
    summary: dict[int, tuple[bool, NextJamaat | None]] = {}
    for masjid_id in masjid_ids:
        rows = grouped.get(masjid_id, [])
        has = any(a is not None or j is not None for _p, a, j in rows)
        summary[masjid_id] = (has, next_jamaat(rows, now))
    return summary


def current_year() -> int:
    return dt.datetime.now(ZoneInfo(get_settings().app_timezone)).year


def _latest(rows) -> dt.datetime | None:
    return max((r.updated_at for r in rows), default=None)


async def build_timings(session: AsyncSession, masjid_id: int) -> TimingsResponse:
    """Timings exactly as entered by organisers; nothing is calculated."""
    year = current_year()
    daily_rows = (
        await session.scalars(select(AzaanJamaatTiming).where(AzaanJamaatTiming.masjid_id == masjid_id))
    ).all()
    jumuah_rows = (
        await session.scalars(
            select(JumuahTiming).where(JumuahTiming.masjid_id == masjid_id).order_by(JumuahTiming.shift)
        )
    ).all()
    eid_rows = (
        await session.scalars(
            select(EidTiming)
            .where(EidTiming.masjid_id == masjid_id, EidTiming.year.in_((year, year + 1)))
            .order_by(EidTiming.year, EidTiming.eid_type)
        )
    ).all()

    by_prayer = {r.prayer: r for r in daily_rows}
    daily = [
        DailyTiming(
            prayer=prayer,
            azaan_time=by_prayer[prayer].azaan_time if prayer in by_prayer else None,
            jamaat_time=by_prayer[prayer].jamaat_time if prayer in by_prayer else None,
        )
        for prayer in PRAYERS
    ]
    has_daily = any(d.azaan_time or d.jamaat_time for d in daily)

    return TimingsResponse(
        masjid_id=masjid_id,
        timezone=get_settings().app_timezone,
        has_timings=has_daily or bool(jumuah_rows) or bool(eid_rows),
        daily=daily,
        daily_updated_at=_latest(daily_rows) if has_daily else None,
        jumuah=[JumuahShift.model_validate(r, from_attributes=True) for r in jumuah_rows],
        jumuah_updated_at=_latest(jumuah_rows),
        eid=[EidEntry.model_validate(r, from_attributes=True) for r in eid_rows],
        eid_updated_at=_latest(eid_rows),
    )
