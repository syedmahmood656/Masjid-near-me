"""Maintenance commands. Run inside the api container:

    docker compose exec api python -m app.cli seed-demo            # optional demo masjids (Hyderabad, Karimnagar)
    docker compose exec api python -m app.cli seed-demo --remove   # delete them again
    docker compose exec api python -m app.cli import-csv /tmp/masjids.csv [--dry-run]
    docker compose exec api python -m app.cli refetch               # make the next searches re-query OpenStreetMap
    docker compose exec api python -m app.cli check-overpass --lat 17.385 --lng 78.4867   # why are no masjids loading?
    docker compose exec api python -m app.cli import-osm-file /tmp/telangana.json         # load masjids from a downloaded Overpass file
"""
import argparse
import asyncio
import csv
import json
import time
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from app.config import get_settings
from app.db import SessionLocal, engine
from app.services.overpass import QUERY, OverpassBadReply, OverpassRemark, check_remark, parse_elements, read_payload, upsert_masjids
from app.schemas_admin import MasjidCreate

DEMO_PREFIX = "[DEMO] "

# Fictional masjids spread around each city centre: for trying the app out, NOT real places.
DEMO_CITIES = {
    "Hyderabad": (17.3850, 78.4867),
    "Karimnagar": (18.4386, 79.1288),
}
DEMO_NAMES = ["Masjid Noor", "Masjid Rahmat", "Masjid Taqwa", "Masjid Furqan"]
DEMO_OFFSETS = [(0.004, 0.003), (-0.006, 0.008), (0.010, -0.007), (-0.012, -0.010)]

INSERT = text(
    """
    INSERT INTO masjids (name, location, address, city, phone, facilities, source)
    VALUES (:name, ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision), CAST(:lat AS double precision)), 4326)::geography,
            :address, :city, :phone, CAST(:facilities AS jsonb), 'manual')
    RETURNING id
    """
)
NEAR_SAME_NAME = text(
    "SELECT 1 FROM masjids WHERE lower(name) = lower(:name) "
    "AND ST_DWithin(location, ST_SetSRID(ST_MakePoint(CAST(:lng AS double precision), CAST(:lat AS double precision)), 4326)::geography, 30) LIMIT 1"
)


async def seed_demo(session: AsyncSession) -> int:
    """Adds demo masjids (and example timings for the first of each city). Safe to run repeatedly."""
    created = 0
    for city, (lat, lng) in DEMO_CITIES.items():
        for i, (name, (dlat, dlng)) in enumerate(zip(DEMO_NAMES, DEMO_OFFSETS, strict=True)):
            full = f"{DEMO_PREFIX}{name} ({city})"
            if await session.scalar(text("SELECT id FROM masjids WHERE name = :n AND source = 'manual'"), {"n": full}):
                continue
            masjid_id = await session.scalar(INSERT, {
                "name": full, "lat": lat + dlat, "lng": lng + dlng, "address": f"Demo address {i + 1}", "city": city,
                "phone": None, "facilities": json.dumps({"wudu": True, "parking": i % 2 == 0, "womens_section": i < 2}),
            })
            created += 1
            if i == 0:
                await session.execute(text(
                    "INSERT INTO azaan_jamaat_timings (masjid_id, prayer, azaan_time, jamaat_time) VALUES "
                    "(:m,'fajr','05:00','05:20'),(:m,'dhuhr','12:45','13:15'),(:m,'asr','16:00','16:30'),(:m,'maghrib','18:20','18:25'),(:m,'isha','19:40','20:00')"), {"m": masjid_id})
                await session.execute(text("INSERT INTO jumuah_timings (masjid_id, shift, khutbah_time, jamaat_time, notes) VALUES (:m,1,'12:45','13:15','Demo data')"), {"m": masjid_id})
    await session.commit()
    return created


async def remove_demo(session: AsyncSession) -> int:
    result = await session.execute(text("DELETE FROM masjids WHERE source = 'manual' AND name LIKE :p"), {"p": f"{DEMO_PREFIX}%"})
    await session.commit()
    return result.rowcount


@dataclass
class ImportReport:
    added: int = 0
    skipped_duplicates: int = 0
    errors: list[str] = field(default_factory=list)


async def import_csv(session: AsyncSession, path: str, dry_run: bool = False) -> ImportReport:
    """CSV columns: name, lat, lng (required); address, city, phone (optional). Rows are validated like the admin form."""
    report = ImportReport()
    with open(path, newline="", encoding="utf-8-sig") as handle:  # utf-8-sig: Excel adds a BOM
        reader = csv.DictReader(handle)
        headers = {h.strip().lower() for h in (reader.fieldnames or [])}
        if not {"name", "lat", "lng"} <= headers:
            report.errors.append("Header row must contain at least: name, lat, lng")
            return report
        for number, raw in enumerate(reader, start=2):  # row 1 is the header
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            try:
                masjid = MasjidCreate(name=row["name"], lat=float(row["lat"]), lng=float(row["lng"]), address=row.get("address"), city=row.get("city"), phone=row.get("phone"))
            except (ValueError, KeyError) as exc:
                report.errors.append(f"Row {number}: {str(exc).splitlines()[0][:120]}")
                continue
            if await session.scalar(NEAR_SAME_NAME, {"name": masjid.name, "lat": masjid.lat, "lng": masjid.lng}):
                report.skipped_duplicates += 1
                continue
            if not dry_run:
                await session.execute(INSERT, {**masjid.model_dump(exclude={"facilities"}), "facilities": "{}"})
            report.added += 1
    if not dry_run:
        await session.commit()
    return report


async def refetch(session: AsyncSession) -> int:
    result = await session.execute(text("DELETE FROM fetched_areas"))
    await session.commit()
    return result.rowcount


def _snippet(response: httpx.Response, limit: int = 110) -> str:
    return " ".join(response.text.split())[:limit]


async def check_overpass(lat: float, lng: float, radius_m: int = 5000) -> list[str]:
    """Asks every configured Overpass server the same question the app asks and explains what came back."""
    settings = get_settings()
    lines = []
    ok_count = 0
    timeout = httpx.Timeout(settings.overpass_timeout, connect=settings.overpass_connect_timeout)
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": settings.user_agent}) as client:
        for url in settings.overpass_urls:
            host = httpx.URL(url).host
            started = time.monotonic()
            try:
                response = await client.post(url, data={"data": QUERY.format(radius=radius_m, lat=lat, lng=lng)})
                took = time.monotonic() - started
                if response.status_code != 200:
                    hint = {
                        429: "rate limited: too many requests from your network, wait a few minutes",
                        502: "bad gateway: the server (or a proxy on your network) failed to answer",
                        503: "server unavailable", 504: "server overloaded or the query timed out", 403: "blocked by the server",
                    }.get(response.status_code, "")
                    lines.append(f"[FAIL] {host}: HTTP {response.status_code} after {took:.1f}s. {hint}")
                    lines.append(f"         it said: \"{_snippet(response)}\"" if response.text.strip() else "         (empty reply)")
                    continue
                payload = read_payload(response)
                check_remark(payload)
                found = parse_elements(payload)
                ok_count += 1
                lines.append(f"[ OK ] {host}: {len(found)} masjids within {radius_m // 1000} km, in {took:.1f}s" + (f" (e.g. {found[0].name})" if found else " (OpenStreetMap has no tagged masjids here)"))
            except OverpassBadReply as exc:
                lines.append(f"[FAIL] {host}: {exc}. It said: \"{_snippet(response)}\"" if response.text.strip() else f"[FAIL] {host}: {exc} (empty reply)")
            except OverpassRemark as exc:
                lines.append(f"[FAIL] {host}: answered but reported a problem: {exc} (server overloaded; try again later)")
            except (httpx.ConnectError, httpx.ConnectTimeout):
                lines.append(f"[FAIL] {host}: cannot connect. The container has no internet access, DNS is failing, or a firewall/VPN/proxy blocks it")
            except httpx.TimeoutException:
                lines.append(f"[FAIL] {host}: timed out after {time.monotonic() - started:.0f}s (server busy)")
            except httpx.HTTPError as exc:
                lines.append(f"[FAIL] {host}: {type(exc).__name__}")
    async with SessionLocal() as session:
        stored = (await session.execute(text("SELECT count(*) FROM masjids"))).scalar_one()
        areas = (await session.execute(text("SELECT count(*) FROM fetched_areas"))).scalar_one()
    lines.append(f"Database: {stored} masjids stored, {areas} area(s) marked as fetched.")
    if not ok_count:
        lines.append("No Overpass server answered usefully from this container. Next steps: (1) run the same test from Windows "
                     "(README: 'Testing from Windows'); (2) wait and retry, public servers are often overloaded; (3) load masjids "
                     "from a file instead: README 'Importing from a file'. That works even when live fetching does not.")
    if areas and not stored:
        lines.append("Areas are marked fetched but no masjids are stored: run `python -m app.cli refetch` to clear them.")
    return lines


@dataclass
class FileImportReport:
    found: int = 0
    added: int = 0
    skipped: int = 0
    warning: str = ""


async def import_osm_file(session: AsyncSession, path: str, chunk: int = 500) -> FileImportReport:
    """Loads masjids from an Overpass JSON file (e.g. exported from overpass-turbo.eu). Existing OSM masjids are updated
    in place (manual edits win); re-running with the same file is harmless."""
    with open(path, encoding="utf-8-sig") as handle:
        try:
            payload = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path} is not a JSON file ({exc.msg}). In Overpass Turbo use Export > Data > 'raw OSM data' with [out:json] in the query.") from exc
    if not isinstance(payload, dict) or "elements" not in payload:
        raise ValueError("That JSON has no 'elements' list: it does not look like an Overpass result.")
    report = FileImportReport()
    try:
        check_remark(payload)
    except OverpassRemark as exc:
        report.warning = f"The file carries an Overpass error note ({exc}); it may be incomplete."
    masjids = parse_elements(payload)
    report.found = len(masjids)
    before = (await session.execute(text("SELECT count(*) FROM masjids"))).scalar_one()
    for start in range(0, len(masjids), chunk):
        await upsert_masjids(session, masjids[start:start + chunk])
    await session.commit()
    report.added = (await session.execute(text("SELECT count(*) FROM masjids"))).scalar_one() - before
    report.skipped = report.found - report.added
    return report


async def _main(args: argparse.Namespace) -> None:
    async with SessionLocal() as session:
        if args.command == "seed-demo":
            if args.remove:
                print(f"Removed {await remove_demo(session)} demo masjids.")
            else:
                print(f"Added {await seed_demo(session)} demo masjids (names start with '{DEMO_PREFIX.strip()}').")
        elif args.command == "import-csv":
            report = await import_csv(session, args.path, args.dry_run)
            verb = "Would add" if args.dry_run else "Added"
            print(f"{verb} {report.added} masjids; skipped {report.skipped_duplicates} duplicates; {len(report.errors)} problem rows.")
            for error in report.errors:
                print("  ", error)
        elif args.command == "import-osm-file":
            try:
                report = await import_osm_file(session, args.path)
            except (OSError, ValueError) as exc:
                print(f"Could not import: {exc}")
            else:
                print(f"Read {report.found} masjids from the file: {report.added} new, {report.skipped} already stored (updated in place).")
                if report.warning:
                    print("Warning:", report.warning)
        elif args.command == "check-overpass":
            for line in await check_overpass(args.lat, args.lng, args.radius_km * 1000):
                print(line)
        elif args.command == "refetch":
            print(f"Cleared {await refetch(session)} cached areas: the next search in each area queries OpenStreetMap again.")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("seed-demo", help="add (or --remove) fictional demo masjids")
    demo.add_argument("--remove", action="store_true")
    imp = sub.add_parser("import-csv", help="bulk-add masjids from a CSV file")
    imp.add_argument("path")
    imp.add_argument("--dry-run", action="store_true")
    sub.add_parser("refetch", help="forget which areas were fetched from OpenStreetMap")
    osm = sub.add_parser("import-osm-file", help="load masjids from an Overpass JSON file")
    osm.add_argument("path")
    chk = sub.add_parser("check-overpass", help="test the OpenStreetMap data servers from inside the container")
    chk.add_argument("--lat", type=float, default=17.385)
    chk.add_argument("--lng", type=float, default=78.4867)
    chk.add_argument("--radius-km", type=int, default=5)
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
