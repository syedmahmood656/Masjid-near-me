from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_session
from app.models import Masjid
from app.schemas import TimingsResponse
from app.services.timings import build_timings

router = APIRouter(prefix="/api", tags=["timings"])


@router.get("/masjids/{masjid_id}/timings", response_model=TimingsResponse)
async def masjid_timings(
    masjid_id: int, session: Annotated[AsyncSession, Depends(get_session)]
) -> TimingsResponse:
    """Timings exactly as entered by organisers; nothing is calculated."""
    if await session.scalar(select(Masjid.id).where(Masjid.id == masjid_id)) is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    return await build_timings(session, masjid_id)
