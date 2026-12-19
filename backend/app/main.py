import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal, engine, get_session
from app.deps import get_google_places, get_nominatim, get_overpass
from app.routers import admin, admin_super, geocode, masjids, timings
from app.services.accounts import seed_superadmin

log = logging.getLogger("namaz")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        async with SessionLocal() as session:
            await seed_superadmin(session, get_settings())
    except Exception:  # the API should still start (and report via /api/health) if the DB is not ready
        log.exception("Could not check or seed the superadmin account")
    yield
    await get_overpass().aclose()
    await get_nominatim().aclose()
    await get_google_places().aclose()
    await engine.dispose()


app = FastAPI(
    title="Namaz Finder API",
    version="2.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
    lifespan=lifespan,
)
app.include_router(masjids.router)
app.include_router(geocode.router)
app.include_router(timings.router)
app.include_router(admin.router)
app.include_router(admin_super.router)


@app.get("/api/health", tags=["health"])
async def health(session: Annotated[AsyncSession, Depends(get_session)]) -> dict[str, str]:
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}
