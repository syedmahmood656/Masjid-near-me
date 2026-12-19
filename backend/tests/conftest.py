import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Must be set before the app is imported.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://namaz:namaz@localhost:5432/namaz_test"
)
os.environ["OVERPASS_MIN_INTERVAL"] = "0"
os.environ["NOMINATIM_MIN_INTERVAL"] = "0"
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="namaz-uploads-")
os.environ["SUPERADMIN_EMAIL"] = ""
os.environ["SUPERADMIN_PASSWORD"] = ""

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.deps import get_login_limiters, get_nominatim, get_overpass  # noqa: E402
from app.main import app  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
HYD = (17.3850, 78.4867)  # test origin


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


@pytest_asyncio.fixture(autouse=True)
async def clean_db(migrated_db):
    async with SessionLocal() as session:
        await session.execute(
            text("TRUNCATE masjids, users, fetched_areas RESTART IDENTITY CASCADE")
        )
        await session.commit()
    get_overpass.cache_clear()
    get_nominatim.cache_clear()
    get_login_limiters.cache_clear()
    shutil.rmtree(Path(os.environ["UPLOAD_DIR"]) / "masjids", ignore_errors=True)


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def session():
    async with SessionLocal() as s:
        yield s


def node(ident: int, lat: float, lng: float, name: str = "Masjid", **tags) -> dict:
    return {"type": "node", "id": ident, "lat": lat, "lon": lng, "tags": {"name": name, **tags}}


def way(ident: int, lat: float, lng: float, name: str = "Masjid") -> dict:
    return {"type": "way", "id": ident, "center": {"lat": lat, "lon": lng}, "tags": {"name": name}}


PASSWORD = "correct-horse-battery"


async def make_user(session, email: str, role: str = "organiser", password: str = PASSWORD, active: bool = True):
    from app.models import User
    from app.security import hash_password

    user = User(email=email, password_hash=hash_password(password), role=role, is_active=active)
    session.add(user)
    await session.commit()
    return user


async def make_masjid(session, name: str = "Test Masjid", lng: float = 78.47) -> int:
    row = await session.execute(
        text(
            "INSERT INTO masjids (name, location, source) VALUES "
            "(:n, ST_SetSRID(ST_MakePoint(:lng, 17.36), 4326)::geography, 'manual') RETURNING id"
        ),
        {"n": name, "lng": lng},
    )
    await session.commit()
    return row.scalar_one()


async def assign(session, user_id: int, masjid_id: int) -> None:
    await session.execute(
        text("INSERT INTO masjid_organisers (user_id, masjid_id) VALUES (:u, :m)"), {"u": user_id, "m": masjid_id}
    )
    await session.commit()


async def auth(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    res = await client.post("/api/admin/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}
